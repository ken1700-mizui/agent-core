"""pre-3a G06e: the fixes decided after the Q12 review (docs/reviews/G06E_Q12_FIXES.md).

1. P1 keeps the mark of what it has verified (the folded state, ``head_seq`` and
   ``head_hash``) in memory and, given a ``SpendCheckpointStore``, in a P1-only place
   with P1's MAC. It reads on from the mark, checks the chain joins the mark, and folds
   only what follows. A read that fails part way still moves the mark by what it
   received and verified, so a ledger of any size loads over enough windows, also
   across P1 restarts. A rewritten mark is refused.
2. The admin client keeps nothing: only verified records are kept (by the ledger), and
   a bad page once is read again and passes when the next answer is right.
3. An encoded format character (``%E2%80%8E`` and its kind) in what is carried is
   refused (``FORMAT_CHAR_NOT_ALLOWED``).
4. A hold fits ``amount_max`` together with the holds and the charged amount
   (``actual + pending``) of its allocation.
5. The hold of a call that was not sent is settled at reconciliation with ``kept=0``.

Fakes only (fake stores, the P3 decision over a fake backend with a real AF_UNIX socket
pair per exchange, files under pytest's own basetemp). Cost: $0.
"""

from __future__ import annotations

import json
import os
import stat
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.spend_checkpoint_file import (
    MAX_CHECKPOINT_BYTES,
    CheckpointFileError,
    SpendCheckpointFile,
)
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.chain import GENESIS_HASH, entry_hash, month_resume_message, seal
from agent_core.spend.checkpoint import make_checkpoint, seal_checkpoint
from agent_core.spend.errors import (
    SpendHoldNotSendableError,
    SpendIntegrityError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import fold, fold_more
from agent_core.spend.store import StoreReadError
from agent_core.spend.types import (
    Allocate,
    Charge,
    EnvelopeOpen,
    HoldNextMonth,
    HoldSettle,
    MonthStop,
    SignedEntry,
)
from agent_core_egress import ledger_admin
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.ledger_admin import BackendReadError, LedgerAdminService
from agent_core_egress.request import CanonicalRequest, build_http11, canonicalize, check_request
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.egress_fakes import FakeClock
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

P1_UID = os.getuid()
DEC = "2026-12"
JAN = "2027-01"
LEDGER_ID = "ledger-a"


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1")


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"o" * 32, key_id="owner-1")


class MemCheckpoint:
    """A ``SpendCheckpointStore`` in memory; faults on demand."""

    def __init__(self) -> None:
        self.data: bytes | None = None
        self.saves = 0
        self.loads = 0
        self.fail_load = False
        self.fail_save = False

    def load(self) -> bytes | None:
        self.loads += 1
        if self.fail_load:
            raise OSError("injected")
        return self.data

    def save(self, data: bytes) -> None:
        if self.fail_save:
            raise OSError("injected")
        self.data = data
        self.saves += 1


def _ledger(
    store: FakeSpendStore | None = None, checkpoint: MemCheckpoint | None = None
) -> tuple[SpendLedger, FakeSpendStore]:
    # G16: a handle on a store the test hands in (it may hold records) is opened as a
    # restart whose restore is applied; one on a new store as a first start
    start = LedgerStart.first() if store is None else applied_restart()
    store = store if store is not None else FakeSpendStore()
    ledger = SpendLedger(
        store=store,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        checkpoint=checkpoint,
        start=start,
    )
    return ledger, store


def _open(ledger: SpendLedger, month: str = DEC, *, amount: int = 10_000, cap: int = 10_000,
          env: str = "a") -> SignedEntry:  # fmt: skip
    return ledger.open_envelope(
        envelope_id=f"env-{env}-{month}", env_id=f"env-{env}", month=month, amount=amount,
        monthly_cap=cap,
    )  # fmt: skip


def _alloc(ledger: SpendLedger, n: int, amount_max: int = 100, month: str = DEC) -> SignedEntry:
    return ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id="env-a",
        month=month,
        amount_max=amount_max,
    )


def _reads(store: FakeSpendStore) -> list[int]:
    return [n for op, n in store.calls if op == "read"]


def _integrity(fn: Callable[[], object]) -> SpendIntegrityError:
    with pytest.raises(SpendIntegrityError) as exc:
        fn()
    return exc.value


def _reseal(entry: SignedEntry, **update: Any) -> SignedEntry:
    body = entry.body.model_copy(update=update)
    return seal(seq=entry.seq, prev_hash=entry.prev_hash, body=body, signer=_p1())


def _three() -> tuple[SpendLedger, FakeSpendStore]:
    ledger, store = _ledger()
    _open(ledger)
    _alloc(ledger, 1)
    _alloc(ledger, 2)
    return ledger, store


# ================================================================== 1. the mark in memory


def test_a_warm_ledger_reads_on_from_its_mark() -> None:
    ledger, store = _three()
    store.calls.clear()
    assert ledger.state().head_seq == 3
    # The mark is the state read before the last append (seq 2): its own record
    # again, then what follows.
    assert _reads(store) == [2]
    _alloc(ledger, 3)
    assert ledger.state().head_seq == 4
    assert _reads(store) == [2, 3, 3]


def test_the_first_read_of_a_new_ledger_starts_at_one() -> None:
    _, store = _three()
    store.calls.clear()
    fresh, _ = _ledger(store)
    assert fresh.state().head_seq == 3
    assert _reads(store) == [1]


def test_a_state_given_out_does_not_move_later() -> None:
    ledger, _ = _three()
    before = ledger.state()
    _alloc(ledger, 3)
    after = ledger.state()
    assert (before.head_seq, after.head_seq) == (3, 4)
    assert before.allocation("alloc-3") is None
    assert after.allocation("alloc-3") is not None
    assert before.month_usage(DEC) == 200
    assert after.month_usage(DEC) == 300


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("body", "SIGNATURE"),
        ("key", "SIGNATURE"),
        ("link", "PREV_HASH"),
        ("seq", "SEQ"),
        ("p1_signed", "MARK_MISMATCH"),
    ],
)
def test_a_changed_mark_record_is_refused_by_reason(change: str, reason: str) -> None:
    ledger, store = _three()
    ledger.state()
    last = store.entries[-1]
    if change == "body":
        data = last.model_dump()
        data["body"]["amount_max"] = 1
        store.entries[-1] = SignedEntry.model_validate(data)
    elif change == "key":
        other = HmacSha256Signer(key=b"z" * 32, key_id="spend-test-1")
        store.entries[-1] = seal(seq=3, prev_hash=last.prev_hash, body=last.body, signer=other)
    elif change == "link":
        store.entries[-1] = seal(seq=3, prev_hash=GENESIS_HASH, body=last.body, signer=_p1())
    elif change == "seq":
        store.entries[-1] = seal(seq=4, prev_hash=last.prev_hash, body=last.body, signer=_p1())
    else:  # another record at the mark's seq, with P1's signature: a fork
        store.entries[-1] = _reseal(last, alloc_id="alloc-x", run_id="run-x", run_plan_id="p-x")
    err = _integrity(ledger.state)
    assert (err.reason, err.seq) == (reason, 3)


def test_a_ledger_shorter_than_the_mark_is_refused() -> None:
    ledger, store = _three()
    ledger.state()
    store.entries.pop()
    err = _integrity(ledger.state)
    assert (err.reason, err.seq) == ("MARK_MISSING", 3)


def test_a_refused_mark_stays_refused_and_nothing_moves() -> None:
    ledger, store = _three()
    good = ledger.state()
    last = store.entries[-1]
    store.entries[-1] = _reseal(last, alloc_id="alloc-x", run_id="run-x", run_plan_id="p-x")
    assert _integrity(ledger.state).reason == "MARK_MISMATCH"
    store.entries[-1] = last  # the store answers right again: the mark still joins
    assert ledger.state().head_hash == good.head_hash


def test_fold_more_continues_a_fold_without_changing_it() -> None:
    _, store = _three()
    base = fold(store.entries[:2], _p1())
    more = fold_more(base, store.entries[2:], _p1())
    assert (base.head_seq, more.head_seq) == (2, 3)
    assert more.head_hash == fold(store.entries, _p1()).head_hash
    with pytest.raises(SpendIntegrityError) as exc:
        fold_more(base, store.entries[1:], _p1())  # not the next seq
    assert (exc.value.reason, exc.value.seq) == ("SEQ", 2)
    assert base.head_seq == 2


# ================================================================== 1. the checkpoint


def test_the_mark_is_saved_and_a_restart_reads_only_what_follows() -> None:
    cp = MemCheckpoint()
    ledger, store = _ledger(checkpoint=cp)
    _open(ledger)
    _alloc(ledger, 1)
    _alloc(ledger, 2)
    ledger.state()
    assert cp.data is not None
    _alloc(ledger, 3)  # written by this P1, then P1 restarts
    store.calls.clear()
    restarted, _ = _ledger(store, cp)
    state = restarted.state()
    assert state.head_seq == 4
    assert _reads(store) == [3]  # the mark saved before ALLOCATE 3, then 4
    assert state.allocation("alloc-1") is not None


def test_a_restart_with_the_same_head_reads_one_record() -> None:
    cp = MemCheckpoint()
    ledger, store = _ledger(checkpoint=cp)
    _open(ledger)
    _alloc(ledger, 1)
    state = ledger.state()
    store.calls.clear()
    restarted, _ = _ledger(store, cp)
    again = restarted.state()
    assert _reads(store) == [2]
    assert (again.head_seq, again.head_hash) == (state.head_seq, state.head_hash)
    assert again.month_usage(DEC) == state.month_usage(DEC)
    assert again.entry_by_key(store.entries[0].idempotency_key) == store.entries[0]


def test_a_restored_state_takes_the_same_decisions() -> None:
    cp = MemCheckpoint()
    ledger, store = _ledger(checkpoint=cp)
    _open(ledger, amount=250, cap=1000)
    _alloc(ledger, 1)
    _alloc(ledger, 2)
    ledger.state()
    restarted, _ = _ledger(store, cp)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(restarted, 3)
    assert exc.value.reason == "OVER_ENVELOPE"
    assert _alloc(restarted, 2) == store.entries[2]  # the same key: the same record
    with pytest.raises(SpendRefusedError) as used:
        restarted.allocate(alloc_id="alloc-9", run_plan_id="plan-1", run_id="run-9",
                           env_id="env-a", month=DEC, amount_max=1)  # fmt: skip
    assert used.value.reason == "RUN_PLAN_USED"


def _checkpointed() -> tuple[SpendLedger, FakeSpendStore, MemCheckpoint]:
    cp = MemCheckpoint()
    ledger, store = _ledger(checkpoint=cp)
    _open(ledger)
    _alloc(ledger, 1)
    _alloc(ledger, 2)
    ledger.state()
    return ledger, store, cp


def _doc(cp: MemCheckpoint) -> dict[str, Any]:
    assert cp.data is not None
    doc: dict[str, Any] = json.loads(cp.data)
    return doc


@pytest.mark.parametrize(
    "edit",
    ["head_seq", "allocation", "drop_last_entry", "mac_value", "mac_key_id", "ledger_id"],
)
def test_a_rewritten_checkpoint_is_refused(edit: str) -> None:
    _, store, cp = _checkpointed()
    doc = _doc(cp)
    body = doc["body"]
    if edit == "head_seq":
        body["head_seq"] = 2
    elif edit == "allocation":
        body["allocs"][0]["amount_max"] = 1
    elif edit == "drop_last_entry":
        body["entries"].pop()
    elif edit == "mac_value":
        doc["mac"]["value"] = "0" * 64
    elif edit == "mac_key_id":
        doc["mac"]["key_id"] = "someone-else"
    else:
        body["ledger_id"] = "ledger-b"
    cp.data = json.dumps(doc).encode()
    restarted, _ = _ledger(store, cp)
    store.calls.clear()
    assert _integrity(restarted.state).reason == "CHECKPOINT_SIGNATURE"
    assert _reads(store) == []  # nothing is read from the start instead


def test_a_checkpoint_of_another_ledger_is_refused() -> None:
    _, store, cp = _checkpointed()
    doc = _doc(cp)
    doc["body"]["ledger_id"] = "ledger-b"
    cp.data = seal_checkpoint(doc["body"], _p1())
    restarted, _ = _ledger(store, cp)
    assert _integrity(restarted.state).reason == "CHECKPOINT_LEDGER"


@pytest.mark.parametrize(
    "edit",
    [
        "drop_last_entry",
        "head_hash",
        "entry_signature",
        "last_signature",
        "entry_order",
        "head_seq",
    ],
)
def test_a_p1_signed_checkpoint_that_does_not_hold_together_is_refused(edit: str) -> None:
    _, store, cp = _checkpointed()
    body = _doc(cp)["body"]
    if edit == "drop_last_entry":
        body["entries"].pop()
    elif edit == "head_hash":
        body["head_hash"] = "sha256:" + "0" * 64
    elif edit == "entry_signature":
        body["entries"][1]["signature"]["value"] = "0" * 64
    elif edit == "last_signature":
        # Only the signature check finds this one: the head is the last record, so no
        # later link covers it, and the head hash is made again to match.
        body["entries"][-1]["signature"]["value"] = "0" * 64
        body["head_hash"] = entry_hash(SignedEntry.model_validate(body["entries"][-1]))
    elif edit == "entry_order":
        body["entries"][0], body["entries"][1] = body["entries"][1], body["entries"][0]
    else:
        body["head_seq"] = 2
    cp.data = seal_checkpoint(body, _p1())
    restarted, _ = _ledger(store, cp)
    assert _integrity(restarted.state).reason == "CHECKPOINT_INVALID"


def test_a_signed_checkpoint_ahead_of_the_ledger_is_refused() -> None:
    _, store, cp = _checkpointed()
    store.entries.pop()
    restarted, _ = _ledger(store, cp)
    err = _integrity(restarted.state)
    assert (err.reason, err.seq) == ("MARK_MISSING", 3)


def test_a_signed_checkpoint_of_a_fork_is_refused() -> None:
    _, store, cp = _checkpointed()
    last = store.entries[-1]
    store.entries[-1] = _reseal(last, alloc_id="alloc-x", run_id="run-x", run_plan_id="p-x")
    restarted, _ = _ledger(store, cp)
    assert _integrity(restarted.state).reason == "MARK_MISMATCH"


@pytest.mark.parametrize(
    "data",
    [b"", b"not json", b"[]", b'{"v":1}', b'{"v":2,"body":{},"mac":{}}', b"\xff\xfe",
     b'{"v":1,"body":{},"mac":{"key_id":"spend-test-1","value":"xyz"}}'],
    ids=["empty", "text", "list", "no-body", "version", "bytes", "mac-form"],
)  # fmt: skip
def test_a_broken_checkpoint_is_refused(data: bytes) -> None:
    # G06f (Q14 2-3): refused like a rewritten one; it read from the start in G06e.
    _, store, cp = _checkpointed()
    cp.data = data
    store.calls.clear()
    restarted, _ = _ledger(store, cp)
    assert _integrity(restarted.state).reason == "CHECKPOINT_BROKEN"
    assert _reads(store) == []
    assert cp.data == data  # left for the owner


def test_no_checkpoint_reads_from_the_start() -> None:
    _, store = _three()
    cp = MemCheckpoint()
    store.calls.clear()
    ledger, _ = _ledger(store, cp)
    assert ledger.state().head_seq == 3
    assert _reads(store) == [1]
    assert cp.saves == 1


def test_a_checkpoint_that_cannot_be_loaded_or_saved_stops_the_run() -> None:
    _, store, cp = _checkpointed()
    cp.fail_load = True
    restarted, _ = _ledger(store, cp)
    with pytest.raises(SpendStoreError) as exc:
        restarted.state()
    assert exc.value.reason == "CHECKPOINT_UNAVAILABLE"
    fresh_cp = MemCheckpoint()
    fresh_cp.fail_save = True
    fresh, _ = _ledger(store, fresh_cp)
    with pytest.raises(SpendStoreError) as saved:
        fresh.state()
    assert saved.value.reason == "CHECKPOINT_UNAVAILABLE"


def test_the_checkpoint_is_saved_only_when_the_mark_moves() -> None:
    _, store, cp = _checkpointed()
    restarted, _ = _ledger(store, cp)
    saves = cp.saves
    restarted.state()
    restarted.state()
    assert cp.saves == saves
    _alloc(restarted, 3)
    restarted.state()
    assert cp.saves == saves + 1


def test_make_checkpoint_needs_p1s_key() -> None:
    ledger, store = _three()
    data = make_checkpoint(ledger.state(), _p1())
    cp = MemCheckpoint()
    cp.data = data
    restarted, _ = _ledger(store, cp)
    assert restarted.state().head_seq == 3
    cp.data = make_checkpoint(ledger.state(), HmacSha256Signer(key=b"z" * 32, key_id="other"))
    restarted, _ = _ledger(store, cp)
    assert _integrity(restarted.state).reason == "CHECKPOINT_SIGNATURE"


# ================================================================== 1+2. the admin channel


class _Rig:
    """The G02 ledger over the admin channel (P3's decision, a fake backend, a real
    AF_UNIX socket pair per exchange) with a checkpoint; ``restart`` gives P1 a new
    client and ledger on the same channel and checkpoint."""

    def __init__(self) -> None:
        self.backend = FakeBackend()
        self.clock = FakeClock()
        self.service = LedgerAdminService(
            backend=self.backend,
            audit=FakeAudit(),
            clock=self.clock,
            p1_uid=P1_UID,
            is_stopped=lambda: False,
        )
        self.link = SocketPairLink(self.service)
        self.cp = MemCheckpoint()
        self.restart()

    def restart(self) -> None:
        self.client = LedgerAdminStore(self.link)
        self.ledger = SpendLedger(
            store=self.client, signer=_p1(), checkpoint=self.cp, start=applied_restart()
        )

    @property
    def store(self) -> FakeSpendStore:
        return self.backend.store

    def reads_from(self) -> list[int]:
        return [n for op, n in self.backend.calls if op == "read"]

    def alloc(self, n: int) -> str:
        try:
            return self.ledger.allocate(
                alloc_id=f"alloc-{n}", run_plan_id=f"plan-{n}", run_id=f"run-{n}",
                env_id="env-1", month=DEC, amount_max=1,
            ).body.kind  # fmt: skip
        except SpendStoreError as exc:
            return f"SpendStoreError({exc.reason})"
        except SpendIntegrityError as exc:
            return f"SpendIntegrityError({exc.reason})"


def _fill(store: FakeSpendStore, records: int) -> list[SignedEntry]:
    """``records`` sealed straight into the store (as Q12 did): the envelope the
    ALLOCATEs use, one allocation, then zero CHARGEs on it (a linear fold)."""
    bodies: list[Any] = [
        EnvelopeOpen(envelope_id="env-big", env_id="env-1", month=DEC, amount=10**9,
                     monthly_cap=10**9),
        Allocate(alloc_id="alloc-f", run_plan_id="plan-f", run_id="run-f", env_id="env-1",
                 month=DEC, amount_max=10**8),
    ]  # fmt: skip
    entries: list[SignedEntry] = []
    prev = GENESIS_HASH
    for i in range(1, records + 1):
        body = (
            bodies[i - 1]
            if i <= len(bodies)
            else Charge(
                alloc_id="alloc-f", charge_id=f"c-{i}", actual_confirmed=0, pending_unknown=0
            )
        )
        e = seal(seq=i, prev_hash=prev, body=body, signer=_p1())
        store.raw_append(e)
        entries.append(e)
        prev = entry_hash(e)
    return entries


def test_q12_a_restarted_p1_gets_through_a_ledger_above_15361_records() -> None:
    # Q12 2.1: a fresh client never passed at 15,361 records or more.
    rig = _Rig()
    _fill(rig.store, 20_000)
    assert rig.alloc(1) == "SpendStoreError(UNAVAILABLE)"  # 60 pages, then refused
    assert rig.reads_from() == [1 + 256 * k for k in range(60)]
    assert json.loads(rig.cp.data or b"{}")["body"]["head_seq"] == 15_360
    rig.restart()  # P1 restarts within the same hour: no read is left
    assert rig.alloc(2) == "SpendStoreError(UNAVAILABLE)"
    rig.clock.advance(ledger_admin.RATE_WINDOW_S)
    rig.restart()  # and again in the next hour: it reads on from its mark
    assert rig.alloc(3) == "ALLOCATE"
    assert rig.reads_from()[60] == 15_360
    assert rig.reads_from()[60:79] == [15_360 + 256 * k for k in range(19)]
    rig.restart()
    assert rig.alloc(4) == "ALLOCATE"
    assert rig.ledger.state().head_seq == 20_002


def test_q12_three_windows_and_restarts_in_between_still_load() -> None:
    rig = _Rig()
    _fill(rig.store, 31_000)  # 122 pages: three windows of reads
    outcomes = []
    for hour in range(4):
        rig.restart()
        outcomes.append(rig.alloc(hour))
        rig.clock.advance(ledger_admin.RATE_WINDOW_S)
    assert outcomes == ["SpendStoreError(UNAVAILABLE)"] * 2 + ["ALLOCATE"] * 2
    reads = rig.reads_from()
    assert reads.count(1) == 1  # read from the start only once
    assert rig.ledger.state().head_seq == 31_002


def test_q12_a_bad_page_once_is_read_again_and_passes() -> None:
    # Q12 2.2: the client kept a bad page for good; now nothing unverified is kept.
    rig = _Rig()
    entries = _fill(rig.store, 10)
    raw = [e.model_dump(mode="json") for e in entries]
    raw[5]["body"]["actual_confirmed"] = 1
    rig.backend.read_hooks.append(lambda: raw)
    err = _integrity(rig.ledger.state)
    assert (err.reason, err.seq) == ("SIGNATURE", 6)
    assert rig.cp.data is None
    assert rig.ledger.state().head_seq == 10
    assert rig.alloc(1) == "ALLOCATE"
    rig.clock.advance(ledger_admin.RATE_WINDOW_S)
    assert rig.ledger.state().head_seq == 11


def test_a_bad_page_after_the_mark_does_not_move_it() -> None:
    rig = _Rig()
    entries = _fill(rig.store, 10)
    assert rig.ledger.state().head_seq == 10
    more = _fill_more(rig.store, entries[-1], 3)
    raw = [e.model_dump(mode="json") for e in [entries[-1], *more]]
    raw[2]["body"]["actual_confirmed"] = 5
    rig.backend.read_hooks.append(lambda: raw)
    err = _integrity(rig.ledger.state)
    assert (err.reason, err.seq) == ("SIGNATURE", 12)
    assert json.loads(rig.cp.data or b"{}")["body"]["head_seq"] == 10
    assert rig.ledger.state().head_seq == 13


def _fill_more(store: FakeSpendStore, last: SignedEntry, n: int) -> list[SignedEntry]:
    out: list[SignedEntry] = []
    prev, seq = entry_hash(last), last.seq
    for i in range(n):
        seq += 1
        body = Charge(alloc_id="alloc-f", charge_id=f"m-{seq}-{i}", actual_confirmed=0,
                      pending_unknown=0)  # fmt: skip
        e = seal(seq=seq, prev_hash=prev, body=body, signer=_p1())
        store.raw_append(e)
        out.append(e)
        prev = entry_hash(e)
    return out


def test_a_read_failing_part_way_moves_the_mark_by_what_was_verified() -> None:
    rig = _Rig()
    _fill(rig.store, 700)  # pages from 1, 257, 513

    def fail() -> None:
        raise BackendReadError("injected")

    rig.backend.read_hooks.extend([lambda: None, lambda: None, fail])
    with pytest.raises(SpendStoreError) as exc:
        rig.ledger.state()
    assert exc.value.reason == "UNAVAILABLE"
    assert json.loads(rig.cp.data or b"{}")["body"]["head_seq"] == 512
    rig.restart()
    assert rig.ledger.state().head_seq == 700
    assert rig.reads_from() == [1, 257, 513, 512]  # 512..700: one page


def test_a_part_read_that_fails_its_checks_moves_nothing() -> None:
    rig = _Rig()
    entries = _fill(rig.store, 600)
    raw = [e.model_dump(mode="json") for e in entries[256:513]]  # P3 reads one more
    raw[3]["body"]["actual_confirmed"] = 9

    def fail() -> None:
        raise BackendReadError("injected")

    rig.backend.read_hooks.extend([lambda: None, lambda: raw, fail])
    err = _integrity(rig.ledger.state)
    assert (err.reason, err.seq) == ("SIGNATURE", 260)
    assert rig.cp.data is None
    assert rig.ledger.state().head_seq == 600


def test_the_client_keeps_nothing_and_gives_the_part_it_received() -> None:
    rig = _Rig()
    entries = _fill(rig.store, 700)

    def fail() -> None:
        raise BackendReadError("injected")

    rig.backend.read_hooks.extend([lambda: None, lambda: None, fail])
    with pytest.raises(StoreReadError) as exc:
        rig.client.read(1)
    assert exc.value.partial == tuple(entries[:512])
    assert rig.client.read(600) == tuple(entries[599:])
    assert rig.reads_from() == [1, 257, 513, 600]
    assert rig.client.read(1) == tuple(entries)  # read again from 1: nothing was kept


def test_a_break_in_a_page_gives_only_the_records_before_it() -> None:
    rig = _Rig()
    entries = _fill(rig.store, 10)
    raw = [e.model_dump(mode="json") for e in entries]
    rig.backend.read_hooks.append(lambda: [raw[0], raw[1], raw[3]])  # seq 3 is missing
    with pytest.raises(StoreReadError) as exc:
        rig.client.read(1)
    assert exc.value.partial == tuple(entries[:2])


def test_a_warm_p1_costs_one_read_and_one_append_per_allocate() -> None:
    rig = _Rig()
    _fill(rig.store, 3_000)
    assert rig.alloc(1) == "ALLOCATE"
    before = rig.link.exchanges
    assert [rig.alloc(n) for n in range(2, 7)] == ["ALLOCATE"] * 5
    assert rig.link.exchanges - before == 10


def test_store_read_error_has_an_empty_part_by_default() -> None:
    assert StoreReadError("x").partial == ()


# ================================================================== 1. the checkpoint file


def _private_dir(tmp_path: Path) -> Path:
    d = tmp_path / "p1"
    d.mkdir(mode=0o700)
    os.chmod(d, 0o700)
    return d


def test_the_file_is_written_0600_and_read_back(tmp_path: Path) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json")
    assert f.load() is None
    f.save(b"one")
    f.save(b"two")
    assert f.load() == b"two"
    info = os.stat(f.path)
    assert stat.S_IMODE(info.st_mode) == 0o600
    assert info.st_uid == os.geteuid()
    assert sorted(p.name for p in f.path.parent.iterdir()) == ["mark.json"]


def test_a_file_others_may_read_is_refused(tmp_path: Path) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json")
    f.save(b"one")
    os.chmod(f.path, 0o640)
    with pytest.raises(CheckpointFileError) as exc:
        f.load()
    assert exc.value.reason == "NOT_PRIVATE"


def test_a_folder_others_may_enter_is_refused(tmp_path: Path) -> None:
    d = _private_dir(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    os.chmod(d, 0o755)  # noqa: S103 - the test makes the folder open on purpose
    with pytest.raises(CheckpointFileError) as loaded:
        f.load()
    assert loaded.value.reason == "DIR_NOT_PRIVATE"
    with pytest.raises(CheckpointFileError) as saved:
        f.save(b"two")
    assert saved.value.reason == "DIR_NOT_PRIVATE"


def test_a_symlink_is_refused(tmp_path: Path) -> None:
    d = _private_dir(tmp_path)
    target = d / "real.json"
    SpendCheckpointFile(target).save(b"one")
    (d / "mark.json").symlink_to(target)
    with pytest.raises(CheckpointFileError) as exc:
        SpendCheckpointFile(d / "mark.json").load()
    assert exc.value.reason == "OPEN_FAILED"


def test_a_folder_or_other_file_type_is_refused(tmp_path: Path) -> None:
    d = _private_dir(tmp_path)
    (d / "mark.json").mkdir(mode=0o700)
    with pytest.raises(CheckpointFileError) as exc:
        SpendCheckpointFile(d / "mark.json").load()
    assert exc.value.reason == "NOT_A_FILE"  # G06f: the reason too


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    f = SpendCheckpointFile(tmp_path / "absent" / "mark.json")
    with pytest.raises(CheckpointFileError) as exc:
        f.load()
    assert exc.value.reason == "DIR_UNAVAILABLE"
    with pytest.raises(CheckpointFileError):
        f.save(b"x")


def test_a_file_above_the_limit_is_refused(tmp_path: Path) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json", max_bytes=8)
    f.save(b"12345678")
    assert f.load() == b"12345678"
    with pytest.raises(CheckpointFileError) as saved:
        f.save(b"123456789")
    assert saved.value.reason == "TOO_LARGE"
    f.path.write_bytes(b"123456789")
    os.chmod(f.path, 0o600)
    with pytest.raises(CheckpointFileError) as loaded:
        f.load()
    assert loaded.value.reason == "TOO_LARGE"
    assert MAX_CHECKPOINT_BYTES == 256 * 1024 * 1024


def test_a_left_temporary_file_does_not_block_the_next_save(tmp_path: Path) -> None:
    d = _private_dir(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    (d / "mark.json.tmp").write_bytes(b"half")
    f.save(b"whole")
    assert f.load() == b"whole"


def test_the_ledger_restarts_from_the_file(tmp_path: Path) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json")
    store = FakeSpendStore()
    ledger = SpendLedger(store=store, signer=_p1(), checkpoint=f, start=LedgerStart.first())
    ledger.open_envelope(envelope_id="e1", env_id="env-a", month=DEC, amount=10, monthly_cap=10)
    ledger.state()
    store.calls.clear()
    restarted = SpendLedger(store=store, signer=_p1(), checkpoint=f, start=applied_restart())
    assert restarted.state().head_seq == 1
    assert _reads(store) == [1]
    os.chmod(f.path, 0o644)
    again = SpendLedger(store=store, signer=_p1(), checkpoint=f, start=applied_restart())
    with pytest.raises(SpendStoreError) as exc:
        again.state()
    assert exc.value.reason == "CHECKPOINT_UNAVAILABLE"


# ================================================================== 1. the fold time


def test_a_continued_fold_of_one_record_is_faster_than_a_full_fold() -> None:
    # 1,000 ENVELOPE_OPEN (a quadratic fold). The 10,000-record times are measured in the
    # doc; here only a loose bound so a slow machine does not fail it.
    store = FakeSpendStore()
    prev = GENESIS_HASH
    for i in range(1, 1001):
        body = EnvelopeOpen(envelope_id=f"e-{i}", env_id=f"env-{i}", month=DEC, amount=1,
                            monthly_cap=10**9)  # fmt: skip
        e = seal(seq=i, prev_hash=prev, body=body, signer=_p1())
        store.raw_append(e)
        prev = entry_hash(e)
    base = fold(store.entries[:-1], _p1())
    t0 = time.perf_counter()
    fold(store.entries, _p1())
    full = time.perf_counter() - t0
    t0 = time.perf_counter()
    fold_more(base, store.entries[-1:], _p1())
    more = time.perf_counter() - t0
    assert more < full / 5


# ================================================================== 3. encoded format characters

T0 = datetime(2026, 12, 1, tzinfo=UTC)
JSON = "application/json"
LRM = chr(0x200E)


def _dest() -> Destination:
    return Destination(
        destination_id="fake-model",
        purpose=Purpose.MODEL,
        deployment=Deployment.LOCAL,
        scheme="https",
        host="fake.local.test",
        port=8443,
        allowed_methods=frozenset({"POST", "GET"}),
        allowed_paths=("/v1/messages",),
        allowed_headers=frozenset({"accept", "x-request-tag"}),
        allowed_labels=frozenset({DataLabel.PUBLIC, DataLabel.INTERNAL}),
        credential_header="x-api-key",
        data_policy=DataPolicy(
            status=PolicyStatus.VERIFIED,
            verified_at=T0,
            expires_at=T0 + timedelta(days=90),
            evidence_ref="doc://policy-review-1",
            reviewer="owner",
        ),
        max_request_bytes=1_000_000,
        max_header_count=8,
        max_header_bytes=4096,
        max_query_bytes=4096,
    )


def _raw(**kw: Any) -> CanonicalRequest:
    base: dict[str, Any] = {
        "destination_id": "fake-model",
        "scheme": "https",
        "host": "fake.local.test",
        "port": 8443,
        "method": "GET",
        "path": "/v1/messages",
    }
    base.update(kw)
    return CanonicalRequest(**base)


def _refusal(fn: Callable[[], object]) -> str:
    with pytest.raises(EgressRefusedError) as info:
        fn()
    return info.value.reason


BS = chr(92)
ENCODED = {
    "pct-upper": "a%E2%80%8Eb",
    "pct-lower": "a%e2%80%8eb",
    "pct-zwsp": "a%E2%80%8Bb",
    "pct-bom": "%EF%BB%BFab",
    "pct-tag": "a%F3%A0%80%A0b",
    "backslash-u": f"a{BS}u200eb",
    "backslash-u-upper": f"a{BS}u200Eb",
    "html-hex": "a&#x200E;b",
    "html-dec": "a&#8206;b",
    "html-name": "a&lrm;b",
    "html-zwj-name": "a&zwj;b",
    "pct-then-backslash-u": "a%5Cu200eb",
    "html-of-backslash-u": "a&#92;u200eb",
}


@pytest.mark.parametrize("text", list(ENCODED.values()), ids=list(ENCODED))
def test_an_encoded_format_character_is_refused_where_it_is_carried(text: str) -> None:
    dest = _dest()
    places = {
        "query value": _raw(query=(("q", text),)),
        "query key": _raw(query=((text, "v"),)),
        "header": _raw(headers=(("x-request-tag", text),)),
        "json string": _raw(method="POST", content_type=JSON,
                            body=json.dumps({"t": text}).encode()),
        "json key": _raw(method="POST", content_type=JSON,
                         body=json.dumps({text: [1]}).encode()),
    }  # fmt: skip
    for place, req in places.items():
        assert _refusal(partial(check_request, dest, req)) == "FORMAT_CHAR_NOT_ALLOWED", place
        assert _refusal(partial(build_http11, dest, req, None)) == "FORMAT_CHAR_NOT_ALLOWED"
    refused = _refusal(partial(canonicalize, dest, method="GET", path="/v1/messages",
                               query=(("q", text),)))  # fmt: skip
    assert refused == "FORMAT_CHAR_NOT_ALLOWED"


@pytest.mark.parametrize(
    "text",
    ["%41%42", "100%", "50%25 off", "AT&T", "a &amp; b", "caf%C3%A9", f"{BS}u0041",
     "&#x41;", "&eacute;", "%E2%80", "%E2%80%", "&#x200;", "plain"],
)  # fmt: skip
def test_other_encodings_still_pass(text: str) -> None:
    dest = _dest()
    check_request(dest, _raw(query=(("q", text),)))
    check_request(dest, _raw(headers=(("x-request-tag", text),)))
    check_request(dest, _raw(method="POST", content_type=JSON,
                             body=json.dumps({"t": text}).encode()))  # fmt: skip


def test_a_json_escape_of_a_format_character_is_still_removed_not_refused() -> None:
    # The body's own JSON escape writes the character itself: canonicalize removes it (G06d).
    req = canonicalize(_dest(), method="POST", path="/v1/messages",
                       body=b'{"t":"a' + BS.encode() + b'u200eb"}', content_type=JSON)  # fmt: skip
    assert json.loads(req.body) == {"t": "ab"}
    assert LRM not in req.body.decode()


# ================================================================== 4. holds and the charged amount


def _hold_base(amount_max: int = 500) -> SpendLedger:
    ledger, _ = _ledger()
    _open(ledger, DEC)
    _open(ledger, JAN)
    _alloc(ledger, 1, amount_max)
    return ledger


def _hold(ledger: SpendLedger, amount: int, call: str = "call-1") -> SignedEntry:
    return ledger.hold_next_month(hold_id=f"h-{call}", alloc_id="alloc-1", month=JAN,
                                  call_id=call, amount=amount)  # fmt: skip


def _refused(fn: Callable[[], object]) -> str:
    with pytest.raises(SpendRefusedError) as exc:
        fn()
    return exc.value.reason


def test_a_used_up_allocation_takes_no_hold() -> None:
    ledger = _hold_base()
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=500, pending_unknown=0)
    assert _refused(partial(_hold, ledger, 1)) == "HOLDS_ABOVE_ALLOCATION"


def test_holds_and_the_charged_amount_fit_amount_max_exactly() -> None:
    ledger = _hold_base()
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=200, pending_unknown=100)
    _hold(ledger, 150, "call-1")
    assert _refused(partial(_hold, ledger, 51, "call-2")) == "HOLDS_ABOVE_ALLOCATION"
    _hold(ledger, 50, "call-2")  # 300 charged + 200 held == 500
    assert _refused(partial(_hold, ledger, 1, "call-3")) == "HOLDS_ABOVE_ALLOCATION"


def test_the_pending_amount_counts_too() -> None:
    ledger = _hold_base()
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=0, pending_unknown=450)
    assert _refused(partial(_hold, ledger, 51)) == "HOLDS_ABOVE_ALLOCATION"
    _hold(ledger, 50)


def test_the_actual_amount_counts_too() -> None:
    ledger = _hold_base()
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=450, pending_unknown=0)
    assert _refused(partial(_hold, ledger, 51)) == "HOLDS_ABOVE_ALLOCATION"
    _hold(ledger, 50)


def test_a_ledger_with_a_hold_above_the_charged_rest_fails_its_fold() -> None:
    ledger, store = _ledger()
    _open(ledger, DEC)
    _open(ledger, JAN)
    _alloc(ledger, 1, 500)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=500, pending_unknown=0)
    body = HoldNextMonth(hold_id="h-x", alloc_id="alloc-1", month=JAN, call_id="call-x", amount=1)
    head = store.entries[-1]
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=body, signer=_p1()))
    err = _integrity(ledger.state)
    assert err.reason == "RULE:HOLDS_ABOVE_ALLOCATION"


# ================================================================== 5. unsent holds


def _stopped_jan(jan_cap: int = 300) -> tuple[SpendLedger, FakeSpendStore]:
    ledger, store = _ledger()
    _open(ledger, DEC)
    _open(ledger, JAN, amount=jan_cap, cap=jan_cap)
    _alloc(ledger, 1, 500)
    return ledger, store


def _resume(ledger: SpendLedger, store: FakeSpendStore) -> SignedEntry:
    stop = [e for e in store.entries if isinstance(e.body, MonthStop)][-1]
    assert isinstance(stop.body, MonthStop)
    sig = _owner().sign(month_resume_message(ledger_id=LEDGER_ID, month=stop.body.month,
                                             stop_no=stop.body.stop_no,
                                             stop_hash=entry_hash(stop)))  # fmt: skip
    return ledger.resume_month(month=stop.body.month, stop_no=stop.body.stop_no,
                               stop_hash=entry_hash(stop), owner_signature=sig)  # fmt: skip


def test_an_unsent_hold_is_settled_with_nothing_kept() -> None:
    ledger, store = _stopped_jan()
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, 400)  # puts January over its cap: the hold itself stops it
    view = ledger.state().hold("h-call-1")
    assert view is not None
    assert view.unsent
    assert ledger.state().month_total(JAN) == 400
    entry = ledger.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1")
    assert entry.body == HoldSettle(hold_id="h-call-1", settle_id="s-1", kept=0)
    state = ledger.state()
    assert state.month_total(JAN) == 0
    assert state.hold("h-call-1") is not None
    _resume(ledger, store)  # January fits its cap again
    assert not ledger.state().month_stopped(JAN)
    assert ledger.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1") == entry


def test_a_hold_into_a_month_stopped_before_is_unsent() -> None:
    ledger, _ = _stopped_jan()
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, 400, "call-1")
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, 10, "call-2")
    view = ledger.state().hold("h-call-2")
    assert view is not None
    assert view.unsent
    ledger.settle_unsent_hold(hold_id="h-call-2", settle_id="s-2")
    assert ledger.state().month_total(JAN) == 400


def test_a_hold_that_was_answered_may_have_been_sent() -> None:
    ledger, _ = _stopped_jan()
    _hold(ledger, 100)
    view = ledger.state().hold("h-call-1")
    assert view is not None
    assert not view.unsent
    reason = _refused(partial(ledger.settle_unsent_hold, hold_id="h-call-1", settle_id="s-1"))
    assert reason == "HOLD_MAY_HAVE_BEEN_SENT"
    ledger.settle_hold(hold_id="h-call-1", settle_id="s-1", kept=0)  # the usual way stays


def _two_unsent() -> tuple[SpendLedger, FakeSpendStore]:
    """January stopped by hold A (400 over the cap 300); hold B (10) while stopped;
    A settled as unsent, so January fits its cap again (10) and may be resumed."""
    ledger, store = _stopped_jan()
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, 400, "call-a")
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, 10, "call-b")
    ledger.settle_unsent_hold(hold_id="h-call-a", settle_id="s-a")
    return ledger, store


def test_after_the_owners_resume_an_unsent_hold_may_have_been_sent() -> None:
    ledger, store = _two_unsent()
    view = ledger.state().hold("h-call-b")
    assert view is not None
    assert view.unsent
    _resume(ledger, store)
    assert _hold(ledger, 10, "call-b") == store.entries[-3]  # answered now: it may be sent
    view = ledger.state().hold("h-call-b")
    assert view is not None
    assert not view.unsent
    reason = _refused(partial(ledger.settle_unsent_hold, hold_id="h-call-b", settle_id="s-b"))
    assert reason == "HOLD_MAY_HAVE_BEEN_SENT"


def test_an_unknown_or_settled_hold_is_refused() -> None:
    ledger, _ = _stopped_jan()
    reason = _refused(partial(ledger.settle_unsent_hold, hold_id="h-none", settle_id="s-1"))
    assert reason == "UNKNOWN_HOLD"
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, 400)
    ledger.settle_hold(hold_id="h-call-1", settle_id="s-9", kept=400)
    reason = _refused(partial(ledger.settle_unsent_hold, hold_id="h-call-1", settle_id="s-1"))
    assert reason == "HOLD_SETTLED"


def test_the_unsent_check_is_made_again_when_the_head_moves() -> None:
    ledger, store = _two_unsent()
    other = SpendLedger(
        store=store,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        start=applied_restart(),
    )

    def resume_first(s: FakeSpendStore) -> None:
        del s
        _resume(other, store)  # another writer lifts the stop just before our append

    store.append_faults.append(resume_first)
    reason = _refused(partial(ledger.settle_unsent_hold, hold_id="h-call-b", settle_id="s-b"))
    assert reason == "HOLD_MAY_HAVE_BEEN_SENT"
    assert not any(
        isinstance(e.body, HoldSettle) and e.body.hold_id == "h-call-b" for e in store.entries
    )
