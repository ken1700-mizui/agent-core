"""G18: the answers to G17's judgement points (dev/pre-3a).

1. P1's own mark of the witness head lives in a folder of its own (``WitnessFolder``),
   with the checks of P1's folder; P1's folder put back from an older copy does not bring
   an older mark with it, and the restore gate stops the restart.
2. A write that fails takes effect nowhere: P1's folder (and the witness folder) stops,
   the ledger handle gives no new spending, and the send entrance passes no call -- not one
   byte leaves -- until P1 is started again and reads its folders back. Tested at each
   stage of a call: the hold, the approval's use, the CHARGE, P1's mark of the witness head.
3. A folder is empty (a first start) only when it holds no file at all: one record line,
   one mark, or ``folder.json`` makes it a restart.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.p1_folder import (
    BINDINGS,
    BINDINGS_HEAD,
    CHECKPOINT,
    FOLDER,
    LEDGER,
    LEDGER_HEAD,
    USES_HEAD,
    WITNESS_HEAD,
    HeadMark,
    P1Folder,
    P1FolderError,
    WitnessFolder,
)
from agent_core.spend.chain import GENESIS_HASH
from agent_core.spend.errors import SpendConflictError, SpendRefusedError, SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from pre3a_support.chain import DEC, LEDGER_ID, Chain, body_of, owner_signer, p1_signer
from pre3a_support.crash_ops import Crash, CrashOps
from pre3a_support.spend_fakes import FakeSpendStore

WH = "sha256:" + "7" * 64


def _path(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.mkdir()
    path.chmod(0o700)
    return path


def _reason(call: Callable[[], object]) -> str:
    with pytest.raises(P1FolderError) as exc:
        call()
    return exc.value.reason


class _Marks:
    def __init__(self, mark: HeadMark | None = None) -> None:
        self.kept = mark

    def mark(self) -> HeadMark | None:
        return self.kept

    def raise_mark(self, mark: HeadMark) -> None:
        self.kept = mark


def _p1(path: Path, witness: Any = None, **kw: Any) -> P1Folder:
    return P1Folder(path, ledger_id=LEDGER_ID, witness=witness or _Marks(), **kw)


def _witness(path: Path, **kw: Any) -> WitnessFolder:
    return WitnessFolder(path, ledger_id=LEDGER_ID, **kw)


# ---------------------------------------------------------------- 1. the witness folder


def test_the_witness_folder_has_the_checks_of_p1s_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _path(tmp_path, "witness")
    assert _reason(lambda: _witness(Path("witness"))) == "BAD_PATH"
    assert _reason(lambda: _witness(path / ".." / "witness")) == "BAD_PATH"
    (tmp_path / "link").symlink_to(path)
    assert _reason(lambda: _witness(tmp_path / "link")) == "SYMLINK_IN_PATH"
    assert _reason(lambda: _witness(tmp_path / "none")) == "DIR_UNAVAILABLE"
    path.chmod(0o750)
    assert _reason(lambda: _witness(path)) == "DIR_NOT_PRIVATE"
    path.chmod(0o700)
    real = os.stat

    def stat(name: Any, *args: Any, **kw: Any) -> os.stat_result:
        info = real(name, *args, **kw)
        if name != "..":
            return info
        fields = list(info)
        fields[0] = (info.st_mode & ~0o7777) | 0o777  # the real parent open to all
        return os.stat_result(fields)

    with monkeypatch.context() as m:
        m.setattr(os, "stat", stat)
        assert _reason(lambda: _witness(path)) == "PARENT_NOT_PRIVATE"
    first = _witness(path)
    assert _reason(lambda: _witness(path)) == "FOLDER_IN_USE"
    first.close()
    assert _reason(first.mark) == "CLOSED"


def test_the_two_folders_cannot_be_one(tmp_path: Path) -> None:
    """Each folder holds only its own names: the mark cannot sit in P1's folder, nor P1's
    files in the witness folder, and one folder cannot serve as both."""
    p1 = _path(tmp_path, "p1")
    with _witness(_path(tmp_path, "witness")) as witness:
        _p1(p1, witness).close()
        assert _reason(lambda: _witness(p1)) == "UNKNOWN_ENTRY"
    lone = _path(tmp_path, "lone")
    (lone / WITNESS_HEAD).write_bytes(b"")
    (lone / WITNESS_HEAD).chmod(0o600)
    assert _reason(lambda: _p1(lone)) == "UNKNOWN_ENTRY"
    both = _path(tmp_path, "both")
    with _witness(both) as witness:
        assert _reason(lambda: _p1(both, witness)) == "FOLDER_IN_USE"


def test_crashes_while_the_witness_mark_is_raised(tmp_path: Path) -> None:
    one, two = HeadMark(seq=1, record_hash=WH), HeadMark(seq=2, record_hash=WH)
    count = _path(tmp_path, "count")
    ops = CrashOps(count)
    with _witness(count, ops=ops) as marks:
        marks.raise_mark(one)
        ops.arm()
        marks.raise_mark(two)
        calls = list(ops.calls)
    assert calls[-1] == "fsync_dir"
    for k in range(1, len(calls) + 1):
        for cut in (False, True):
            path = _path(tmp_path, f"k{k}-{int(cut)}")
            ops = CrashOps(path)
            with _witness(path, ops=ops) as marks:
                marks.raise_mark(one)
                ops.arm(stop_at=k)
                with pytest.raises(Crash):
                    marks.raise_mark(two)
            if cut:
                ops.cut_power()
            with _witness(path) as again:
                assert again.mark() in (one, two)


def _chain(tmp_path: Path, **ops: CrashOps) -> Chain:
    witness = _witness(_path(tmp_path, "witness"), ops=ops.get("witness"))
    folder = _p1(_path(tmp_path, "p1"), witness, ops=ops.get("p1"))
    return Chain(folder=folder, witness_folder=witness)


def _spend_twice(chain: Chain, path: Path) -> tuple[dict[str, bytes], int]:
    """Two runs of one call each; P1's folder is copied after the first."""
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    old: dict[str, bytes] = {}
    for n, actual in ((1, 20), (2, 30)):
        chain.start_run(f"plan-{n}", f"run-{n}")
        body = body_of(f"call {n}")
        result = chain.call(f"run-{n}", chain.owner_approves(body, max_cost=40), body=body)
        chain.answer(result, actual=actual)
        chain.finish_run(f"run-{n}")
        if n == 1:
            old = {p.name: p.read_bytes() for p in path.iterdir() if p.name != ".lock"}
    return old, chain.state().month_usage(DEC)


def test_p1s_folder_put_back_alone_leaves_the_mark_and_the_gate_stops_it(
    tmp_path: Path,
) -> None:
    chain = _chain(tmp_path)
    assert chain.folder is not None
    assert chain.witness_folder is not None
    path = chain.folder.path
    old, used = _spend_twice(chain, path)
    assert used == 20 + 30
    newest = chain.witness_folder.mark()
    chain.let_folders_go()
    for name in [p.name for p in path.iterdir() if p.name != ".lock"]:
        (path / name).unlink()
    for name, data in old.items():  # P1's folder only, from the copy after run 1
        (path / name).write_bytes(data)
        (path / name).chmod(0o600)

    decision, restarted = chain.restart_from_folder()

    assert restarted.witness_folder is not None
    assert newest is not None
    mark = restarted.witness_folder.mark()
    assert mark is not None
    assert mark.seq > newest.seq  # raised on from the newest (the restore's own records)
    assert (mark.seq, mark.record_hash) == (chain.witness.head_seq, chain.witness.head_hash)
    assert decision.ledger_rolled_back  # the gate finds the older ledger
    assert decision.usage_floor[DEC] == used
    assert restarted.stopped  # and stops P1 until the owner resumes
    approved = restarted.owner_approves(body_of("after"), max_cost=10)
    blocked = restarted.call("run-2", approved, body=body_of("after"))
    assert (blocked.stage, blocked.reason) == ("RESTORE", "STOPPED")
    assert restarted.state().month_usage(DEC) == used  # not the old copy's 20
    restarted.let_folders_go()


def test_p1s_folder_emptied_with_the_mark_kept_is_no_first_start(tmp_path: Path) -> None:
    chain = _chain(tmp_path)
    assert chain.folder is not None
    path = chain.folder.path
    _, used = _spend_twice(chain, path)
    chain.let_folders_go()
    for name in [p.name for p in path.iterdir() if p.name != ".lock"]:
        (path / name).unlink()

    decision, restarted = chain.restart_from_folder()

    assert restarted.folder is not None
    assert restarted.folder.was_empty
    assert restarted.folder.start.kind == "RESTART"  # the witness mark says P1 ran
    assert decision.ledger_rolled_back
    assert decision.usage_floor[DEC] == used
    assert restarted.stopped
    assert restarted.state().month_usage(DEC) == used
    restarted.let_folders_go()


# ---------------------------------------------------------------- 2. a write that fails


def _handle(store: FakeSpendStore) -> SpendLedger:
    return SpendLedger(
        store=store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.first(),
    )


def _opened() -> tuple[SpendLedger, FakeSpendStore]:
    store = FakeSpendStore()
    ledger = _handle(store)
    ledger.record_first_start()
    ledger.open_envelope(
        envelope_id="envl-1", env_id="env-1", month=DEC, amount=500, monthly_cap=500
    )
    ledger.allocate(
        alloc_id="alloc-1",
        run_plan_id="plan-1",
        run_id="run-1",
        env_id="env-1",
        month=DEC,
        amount_max=100,
    )
    return ledger, store


def _spending(ledger: SpendLedger) -> list[Callable[[], object]]:
    return [
        lambda: ledger.allocate(
            alloc_id="alloc-2",
            run_plan_id="plan-2",
            run_id="run-2",
            env_id="env-1",
            month=DEC,
            amount_max=10,
        ),
        lambda: ledger.hold_call(alloc_id="alloc-1", hold_id="h-2", month=DEC, amount=5),
        lambda: ledger.hold_next_month(
            hold_id="hn-1", alloc_id="alloc-1", month="2027-01", call_id="call-1", amount=5
        ),
    ]


@pytest.mark.parametrize(
    ("faults", "reason"),
    [
        (["fail"], "WRITE_FAILED"),  # nothing written
        (["unknown_before"] * 3, "NOT_CONFIRMED"),  # never confirmed
    ],
)
def test_a_handle_whose_write_failed_gives_no_new_spending(faults: list[Any], reason: str) -> None:
    ledger, store = _opened()
    store.append_faults.extend(faults)
    with pytest.raises(SpendStoreError, match=reason):
        ledger.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=5)
    assert ledger.spending_stopped == reason
    count = len(store.entries)
    assert not store.append_faults  # the store works again; the handle still refuses
    for spend in _spending(ledger):
        with pytest.raises(SpendRefusedError, match="SPENDING_STOPPED"):
            spend()
    assert len(store.entries) == count  # nothing written
    # records of what already happened are still written
    ledger.charge(alloc_id="alloc-1", charge_id="c-1", actual_confirmed=3, pending_unknown=0)
    assert len(store.entries) == count + 1
    # the next start's handle reads the ledger back and is not stopped
    again = SpendLedger(
        store=store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.restart(),
    )
    assert again.spending_stopped is None


def test_a_read_that_fails_before_a_record_is_handed_over_does_not_stop() -> None:
    ledger, store = _opened()
    store.read_faults.append("fail")
    with pytest.raises(SpendStoreError, match="UNAVAILABLE"):
        ledger.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=5)
    assert ledger.spending_stopped is None
    ledger.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=5)


def test_stop_spending_keeps_the_first_reason() -> None:
    ledger, _ = _opened()
    with pytest.raises(ValueError, match="reason"):
        ledger.stop_spending("")
    assert ledger.spending_stopped is None
    ledger.stop_spending("MARK_NOT_WRITTEN")
    ledger.stop_spending("OTHER")
    assert ledger.spending_stopped == "MARK_NOT_WRITTEN"


@pytest.mark.parametrize("fail_on", ["open ledger.jsonl", "fsync ledger.jsonl"])
def test_a_record_that_failed_in_the_folder_takes_effect_nowhere(
    tmp_path: Path, fail_on: str
) -> None:
    """The hold's line may be in the file (its fsync failed): the ledger does not take it
    from memory or the file in this process; it is read only after a restart."""
    path = _path(tmp_path, "p1")
    ops = CrashOps(path)
    with _p1(path, ops=ops) as folder:
        ledger = SpendLedger(
            store=folder.ledger_store,
            signer=p1_signer(),
            owner_verifier=owner_signer(),
            ledger_id=LEDGER_ID,
            start=folder.start,
            checkpoint=folder.checkpoint,
        )
        ledger.record_first_start()
        ledger.open_envelope(
            envelope_id="envl-1", env_id="env-1", month=DEC, amount=500, monthly_cap=500
        )
        ledger.allocate(
            alloc_id="alloc-1",
            run_plan_id="plan-1",
            run_id="run-1",
            env_id="env-1",
            month=DEC,
            amount_max=100,
        )
        head = ledger.state().head_seq
        ops.arm(fail_on=fail_on)
        with pytest.raises(SpendStoreError):
            ledger.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=5)
        ops.arm()
        assert folder.stopped is not None
        assert ledger.spending_stopped is not None
        with pytest.raises(SpendStoreError, match="UNAVAILABLE"):
            ledger.state()  # the state does not move to the hold
    with _p1(path) as again:
        kinds = [e.body.kind for e in again.ledger_store.read(1)]
        assert len(kinds) == head + (1 if fail_on.startswith("fsync") else 0)


# -------- the send entrance: not one byte leaves


def _sent(chain: Chain) -> tuple[int, int]:
    transport = chain.p3.transport
    return len(transport.events), sum(len(c.received) for c in transport.connections)


def _ready(chain: Chain) -> None:
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")


def _after_the_stop(chain: Chain, before: tuple[int, int]) -> None:
    """Stopped: the next call is refused before anything, and no new Run is allocated;
    nothing more left the host."""
    assert chain.entrance is not None
    assert chain.entrance.stopped is not None
    body = body_of("the next call")
    result = chain.call("run-1", chain.owner_approves(body, max_cost=5), body=body)
    assert result.stage == "STOPPED"
    assert result.reason == chain.entrance.stopped
    assert result.call_id == ""  # no hold was asked for
    with pytest.raises((SpendRefusedError, P1FolderError)):
        chain.start_run("plan-2", "run-2")
    assert chain.state().allocation("alloc-run-2") is None
    assert _sent(chain) == before


@pytest.mark.parametrize("fail_on", ["open ledger.jsonl", "fsync ledger.jsonl"])
def test_the_hold_not_written_sends_nothing(tmp_path: Path, fail_on: str) -> None:
    ops = CrashOps(tmp_path / "p1")
    chain = _chain(tmp_path, p1=ops)
    _ready(chain)
    before = _sent(chain)
    ops.arm(fail_on=fail_on)
    with pytest.raises(SpendStoreError):
        chain.call("run-1", chain.owner_approves(body_of("x"), max_cost=40), body=body_of("x"))
    ops.arm()
    assert _sent(chain) == before
    assert chain.ledger.spending_stopped is not None
    with pytest.raises(SpendStoreError):  # the folder stopped: no state to read
        _after_the_stop(chain, before)
    assert chain.entrance is not None
    assert chain.entrance.stopped is not None
    chain.let_folders_go()


def test_the_approvals_use_not_written_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = _chain(tmp_path)
    _ready(chain)
    before = _sent(chain)

    def claim(approval_id: str, max_uses: int) -> bool:
        raise OSError("the use could not be written")

    monkeypatch.setattr(chain.uses, "claim", claim)
    body = body_of("x")
    with pytest.raises(OSError, match="use"):
        chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert chain.ledger.spending_stopped == "USE_NOT_WRITTEN"
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert view.pending_unknown == 0  # nothing left the host: the hold was given back
    _after_the_stop(chain, before)
    chain.let_folders_go()


def test_the_charge_not_written_stops_the_next_call(tmp_path: Path) -> None:
    ops = CrashOps(tmp_path / "p1")
    chain = _chain(tmp_path, p1=ops)
    _ready(chain)
    body = body_of("x")
    result = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert result.sent
    sent = _sent(chain)
    ops.arm(fail_on="open ledger.jsonl")  # the CHARGE of the answer
    with pytest.raises(SpendStoreError, match="WRITE_FAILED"):
        chain.answer(result, actual=25)
    ops.arm()
    # G19: the stop is the folder's, with its first reason (the open that failed)
    assert chain.folder is not None
    assert chain.folder.stopped == "OPEN_FAILED"
    assert chain.ledger.spending_stopped == "OPEN_FAILED"
    with pytest.raises(SpendStoreError):  # P1's folder stopped
        _after_the_stop(chain, sent)
    assert _sent(chain) == sent
    # P1 is started again: it reads its folders back (the hold of the call stays held)
    decision, restarted = chain.restart_from_folder()
    assert restarted.entrance is not None
    assert restarted.entrance.stopped is None
    view = restarted.state().allocation("alloc-run-1")
    assert view is not None
    assert view.actual_confirmed + view.pending_unknown >= 40 or decision.open
    restarted.let_folders_go()


def test_the_mark_not_written_stops_the_next_call(tmp_path: Path) -> None:
    ops = CrashOps(tmp_path / "witness")
    chain = _chain(tmp_path, witness=ops)
    _ready(chain)
    body = body_of("x")
    result = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert result.sent
    sent = _sent(chain)
    ops.arm(fail_on="replace .witness_head.json.tmp witness_head.json")
    with pytest.raises(P1FolderError, match="WRITE_FAILED"):
        chain.answer(result, actual=25)
    ops.arm()
    assert chain.ledger.spending_stopped == "MARK_NOT_WRITTEN"
    view = chain.state().allocation("alloc-run-1")  # the CHARGE itself was written
    assert view is not None
    assert view.actual_confirmed == 25
    _after_the_stop(chain, sent)
    chain.let_folders_go()


def test_a_mark_not_written_outside_the_entrance_stops_it_too(tmp_path: Path) -> None:
    """The glue writes the mark when a Run starts: its failure stops the handle, and the
    entrance with it."""
    ops = CrashOps(tmp_path / "witness")
    chain = _chain(tmp_path, witness=ops)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    before = _sent(chain)
    ops.arm(fail_on="replace .witness_head.json.tmp witness_head.json")
    with pytest.raises(P1FolderError, match="WRITE_FAILED"):
        chain.start_run("plan-1", "run-1")
    ops.arm()
    _after_the_stop(chain, before)
    chain.let_folders_go()


# ---------------------------------------------------------------- 3. the boundary


def _put(path: Path, name: str, data: bytes) -> None:
    (path / name).write_bytes(data)
    (path / name).chmod(0o600)


def _head(kind: str) -> bytes:
    return (
        b'{"hash":"'
        + GENESIS_HASH.encode()
        + b'","kind":"'
        + kind.encode()
        + b'","ledger_id":"'
        + LEDGER_ID.encode()
        + b'","seq":0,"v":1}'
    )


def test_empty_means_no_file_at_all(tmp_path: Path) -> None:
    nothing = _path(tmp_path, "nothing")
    with _p1(nothing) as folder:
        assert folder.was_empty
        assert folder.start.kind == "FIRST"
    leftovers = _path(tmp_path, "leftovers")  # temporary files are not marks
    _put(leftovers, f".{LEDGER_HEAD}.tmp", b"half")
    _put(leftovers, f".{FOLDER}.tmp", b"")
    with _p1(leftovers) as folder:
        assert folder.was_empty
        assert folder.start.kind == "FIRST"


@pytest.mark.parametrize(
    "names",
    [
        (LEDGER_HEAD,),
        (BINDINGS_HEAD,),
        (LEDGER_HEAD, BINDINGS_HEAD),
        (USES_HEAD,),  # G23
        (LEDGER_HEAD, BINDINGS_HEAD, USES_HEAD),
    ],
)
def test_one_mark_makes_it_a_restart(tmp_path: Path, names: tuple[str, ...]) -> None:
    path = _path(tmp_path, "p1")
    kinds = {LEDGER_HEAD: "ledger", BINDINGS_HEAD: "bindings", USES_HEAD: "uses"}
    for name in names:
        _put(path, name, _head(kinds[name]))
    with _p1(path) as folder:
        assert not folder.was_empty
        assert folder.start.kind == "RESTART"
        assert folder.start.restore_pending
    assert sorted(p.name for p in path.iterdir() if p.name != ".lock") == sorted(
        [BINDINGS_HEAD, FOLDER, LEDGER_HEAD, USES_HEAD]
    )  # made to the end


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        (FOLDER, "HEAD_MISSING"),  # folder.json alone: not a first start either
        (CHECKPOINT, "NOT_MADE"),
        (LEDGER, "NOT_MADE"),
        (BINDINGS, "NOT_MADE"),
    ],
)
def test_any_other_file_alone_is_refused_not_taken_as_empty(
    tmp_path: Path, name: str, reason: str
) -> None:
    path = _path(tmp_path, "p1")
    data = (
        b'{"kind":"p1-folder","ledger_id":"' + LEDGER_ID.encode() + b'","v":1}'
        if name == FOLDER
        else b""
    )
    _put(path, name, data)
    assert _reason(lambda: _p1(path)) == reason


# -------- each stop of the entrance is its own (G18 mutants: the handle's or the glue's
# stop came first in the tests above)


def test_a_book_that_cannot_answer_stops_the_entrance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = _chain(tmp_path)
    _ready(chain)
    before = _sent(chain)

    def check_call(run_id: str, *, current_epoch: int, now: object) -> object:
        raise OSError("the book cannot answer")

    monkeypatch.setattr(chain.book, "check_call", check_call)
    body = body_of("x")
    with pytest.raises(OSError, match="book"):
        chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert chain.ledger.spending_stopped == "BOOK_UNAVAILABLE"
    monkeypatch.undo()
    _after_the_stop(chain, before)
    chain.let_folders_go()


def test_a_binding_not_written_when_a_run_starts_stops_the_handle(tmp_path: Path) -> None:
    ops = CrashOps(tmp_path / "p1")
    chain = _chain(tmp_path, p1=ops)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    ops.arm(fail_on="open bindings.jsonl")
    with pytest.raises(P1FolderError):
        chain.start_run("plan-1", "run-1")
    ops.arm()
    # G19: the folder stopped first (the open that failed); the glue's stop came after
    assert chain.folder is not None
    assert chain.folder.stopped == "OPEN_FAILED"
    assert chain.ledger.start.spending_stopped == "BOOK_NOT_WRITTEN"
    assert chain.ledger.spending_stopped == "OPEN_FAILED"
    with pytest.raises(SpendRefusedError, match="SPENDING_STOPPED"):
        chain.ledger.allocate(
            alloc_id="alloc-x",
            run_plan_id="plan-2",
            run_id="run-x",
            env_id="env-1",
            month=DEC,
            amount_max=10,
        )
    chain.let_folders_go()


def test_a_hold_that_failed_before_it_was_handed_over_stops_the_entrance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The handle does not stop itself for a failure before a record was handed to the
    store; the entrance stops it all the same."""
    chain = _chain(tmp_path)
    _ready(chain)
    before = _sent(chain)

    def hold_call(**kw: object) -> object:
        raise SpendStoreError("READ_FAILED")

    monkeypatch.setattr(chain.ledger, "hold_call", hold_call)
    body = body_of("x")
    with pytest.raises(SpendStoreError, match="READ_FAILED"):
        chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    monkeypatch.undo()
    assert chain.ledger.spending_stopped == "HOLD_NOT_WRITTEN"
    _after_the_stop(chain, before)
    chain.let_folders_go()


def test_a_hold_refused_as_stopped_is_the_stopped_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = _chain(tmp_path)
    _ready(chain)
    before = _sent(chain)

    def hold_call(**kw: object) -> object:
        raise SpendRefusedError("SPENDING_STOPPED")

    monkeypatch.setattr(chain.ledger, "hold_call", hold_call)
    body = body_of("x")
    result = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert (result.stage, result.reason) == ("STOPPED", "SPENDING_STOPPED")
    assert _sent(chain) == before
    chain.let_folders_go()


def _sent_call(chain: Chain) -> Any:
    _ready(chain)
    body = body_of("x")
    result = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert result.sent
    return result


def test_a_charge_that_failed_before_it_was_handed_over_stops_the_entrance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = _chain(tmp_path)
    result = _sent_call(chain)
    sent = _sent(chain)

    def charge(**kw: object) -> object:
        raise SpendStoreError("READ_FAILED")

    monkeypatch.setattr(chain.ledger, "charge", charge)
    with pytest.raises(SpendStoreError, match="READ_FAILED"):
        chain.answer(result, actual=25)
    monkeypatch.undo()
    assert chain.ledger.spending_stopped == "CHARGE_NOT_WRITTEN"
    _after_the_stop(chain, sent)
    chain.let_folders_go()


@pytest.mark.parametrize("refusal", [SpendRefusedError("REFUSED"), SpendConflictError("CONFLICT")])
def test_a_refused_charge_does_not_stop_the_entrance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusal: Exception
) -> None:
    """A refusal wrote nothing: it is no failed write."""
    chain = _chain(tmp_path)
    result = _sent_call(chain)

    def charge(**kw: object) -> object:
        raise refusal

    monkeypatch.setattr(chain.ledger, "charge", charge)
    with pytest.raises(type(refusal)):
        chain.answer(result, actual=25)
    monkeypatch.undo()
    assert chain.ledger.spending_stopped is None
    assert chain.entrance is not None
    assert chain.entrance.stopped is None
    chain.let_folders_go()


def test_the_entrance_stops_for_its_own_mark_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entrance's ``after_charge`` failing stops it even when whoever wrote the mark
    did not stop the handle."""
    chain = _chain(tmp_path)
    result = _sent_call(chain)
    sent = _sent(chain)

    def after_charge() -> None:
        raise OSError("the mark could not be written")

    assert chain.entrance is not None
    monkeypatch.setattr(chain.entrance, "_after_charge", after_charge)
    with pytest.raises(OSError, match="mark"):
        chain.answer(result, actual=25)
    monkeypatch.undo()
    assert chain.ledger.spending_stopped == "MARK_NOT_WRITTEN"
    _after_the_stop(chain, sent)
    chain.let_folders_go()


# -------- the folder: the first reason, and a lone head that is not a fresh one


def test_the_folder_keeps_the_first_reason(tmp_path: Path) -> None:
    """The head mark's write fails after the line was written: the folder's reason is
    the first failure (``WRITE_FAILED``), not the store's answer after it."""
    path = _path(tmp_path, "p1")
    ops = CrashOps(path)
    with _p1(path, ops=ops) as folder:
        ledger = _handle_on(folder)
        ops.arm(fail_on=f"replace .{LEDGER_HEAD}.tmp {LEDGER_HEAD}")
        with pytest.raises(SpendStoreError):
            ledger.open_envelope(
                envelope_id="envl-1", env_id="env-1", month=DEC, amount=5, monthly_cap=5
            )
        ops.arm()
        assert folder.stopped == "WRITE_FAILED"


def _handle_on(folder: P1Folder) -> SpendLedger:
    ledger = SpendLedger(
        store=folder.ledger_store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=folder.start,
    )
    ledger.record_first_start()
    return ledger


def test_a_lone_head_that_is_not_fresh_is_not_written_over(tmp_path: Path) -> None:
    """A head mark of seq 3 without its records or ``folder.json``: the making is not
    finished over it (the mark stays, the folder is refused)."""
    path = _path(tmp_path, "p1")
    ahead = _head("ledger").replace(b'"seq":0', b'"seq":3')
    _put(path, LEDGER_HEAD, ahead)
    with pytest.raises(P1FolderError):
        _p1(path)
    assert (path / LEDGER_HEAD).read_bytes() == ahead
