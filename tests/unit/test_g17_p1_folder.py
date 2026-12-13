"""G17: P1's folder, what outlives a crash of P1 (G11-plan B).

1. The folder: P1's own (0700), its real parent P1's or root's and closed, no ``..`` and
   no symlink on the way, one holder at a time, only its own names.
2. Read back after the process is made anew: the ledger (every kind of record), the
   binding book, P1's mark of the witness head, P1's checkpoint; the ledger answers as
   the ledger in memory did.
3. The start: a first start only on an empty folder; a folder that holds anything is
   opened in a restart (G16's rule: the gate and ``RESTORE_APPLIED``).
4. Changed files: a line taken out, put in another order or changed, a file put back
   from an older copy or from another ledger, a hard link, a symlink: refused. Only a
   last line cut off is dropped. No used amount goes down, no binding comes back.
5. Crashes: before and after every call that changes the folder (each write, fsync,
   rename), with the writes kept (the process ended) or lost (the power was cut): the
   folder reads back as before the change or as after it, never anything else.
6. EXT: only the port that hands over a copy.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import p1_folder
from agent_core.adapters.p1_folder import (
    BINDINGS,
    BINDINGS_HEAD,
    CHECKPOINT,
    FOLDER,
    LEDGER,
    LEDGER_HEAD,
    USES_HEAD,
    WITNESS_HEAD,
    FolderCopy,
    HeadMark,
    P1Folder,
    P1FolderError,
    WitnessFolder,
)
from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, BindingState, StartKind
from agent_core.spend.chain import GENESIS_HASH, entry_hash, month_resume_message, seal
from agent_core.spend.errors import SpendIntegrityError, SpendRefusedError, SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.store import (
    AppendStatus,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import (
    Allocate,
    AllocationSeal,
    AnyBody,
    AppliedRestore,
    CallHold,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    FirstStartRecord,
    HoldNextMonth,
    HoldSettle,
    MonthResume,
    MonthStop,
    Release,
    SignedEntry,
    UsageFloor,
)
from pre3a_support.chain import DEC, ENV, LEDGER_ID, Chain, body_of, owner_signer, p1_signer
from pre3a_support.crash_ops import Crash, CrashOps
from pre3a_support.spend_fakes import FakeSpendStore

SITE = "site-g17"
CONFIG_HASH = "sha256:" + "c" * 64
WH = "sha256:" + "7" * 64
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
START_ID = "a" * 32


# ---------------------------------------------------------------- helpers


def _path(tmp_path: Path, name: str = "p1") -> Path:
    path = tmp_path / name
    path.mkdir()
    path.chmod(0o700)
    return path


class _Marks:
    """P1's mark of the witness head kept in memory: the P1 folder's own tests (G18: the
    mark is not in P1's folder; ``WitnessFolder`` has its tests)."""

    def __init__(self, mark: HeadMark | None = None) -> None:
        self.kept = mark

    def mark(self) -> HeadMark | None:
        return self.kept

    def raise_mark(self, mark: HeadMark) -> None:
        self.kept = mark


def _open(path: Path, witness: _Marks | WitnessFolder | None = None, **kw: Any) -> P1Folder:
    return P1Folder(path, ledger_id=LEDGER_ID, witness=witness or _Marks(), **kw)


def _witness(path: Path, **kw: Any) -> WitnessFolder:
    return WitnessFolder(path, ledger_id=LEDGER_ID, **kw)


def _stop_reason(folder: P1Folder | WitnessFolder) -> str | None:
    return folder.stopped


def _reason(call: Callable[[], object]) -> str:
    with pytest.raises(P1FolderError) as exc:
        call()
    return exc.value.reason


def _ledger(folder: P1Folder, start: LedgerStart | None = None) -> SpendLedger:
    return SpendLedger(
        store=folder.ledger_store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=start if start is not None else folder.start,
        checkpoint=folder.checkpoint,
    )


def _spend(ledger: SpendLedger) -> None:
    """A first start's spending: an envelope, two allocations, holds, charges, a
    release (several kinds of record)."""
    ledger.record_first_start()
    ledger.open_envelope(envelope_id="envl-1", env_id=ENV, month=DEC, amount=300, monthly_cap=300)
    for n in (1, 2):
        ledger.allocate(
            alloc_id=f"alloc-{n}",
            run_plan_id=f"plan-{n}",
            run_id=f"run-{n}",
            env_id=ENV,
            month=DEC,
            amount_max=100,
        )
    ledger.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=20)
    ledger.charge(alloc_id="alloc-1", charge_id="c-1", actual_confirmed=15, pending_unknown=0)
    ledger.release(alloc_id="alloc-1", release_id="r-1", release_amount=85)
    ledger.hold_call(alloc_id="alloc-2", hold_id="h-2", month=DEC, amount=30)
    ledger.charge(alloc_id="alloc-2", charge_id="c-2", actual_confirmed=25, pending_unknown=5)


def _pending(ledger: SpendLedger) -> bool:
    return ledger.restore_pending


def _used(ledger: SpendLedger) -> int:
    return ledger.state().month_usage(DEC)


def _approval(approval_id: str = "appr-1", epoch: int = 5, *plans: str) -> SpendApproval:
    return SpendApproval(
        approval_id=approval_id,
        approver="owner",
        approval_epoch=epoch,
        valid_from=NOW - timedelta(hours=1),
        expires_at=NOW + timedelta(days=40),
        monthly_cap=1000,
        model_ids=("model-a",),
        environment_id=ENV,
        site_id=SITE,
        run_plans=tuple(
            RunPlan(
                run_plan_id=plan,
                task_id=f"task-{plan}",
                config_id="cfg-1",
                config_hash=CONFIG_HASH,
                model_id="model-a",
                estimate=50,
                max_cost=100,
            )
            for plan in (plans or ("plan-1", "plan-2", "plan-3"))
        ),
    )


def _request(run: str, plan: str, approval_id: str = "appr-1", epoch: int = 5) -> RunRequest:
    return RunRequest(
        run_id=run,
        run_plan_id=plan,
        approval_id=approval_id,
        approval_epoch=epoch,
        task_id=f"task-{plan}",
        config_id="cfg-1",
        config_hash=CONFIG_HASH,
        model_id="model-a",
        environment_id=ENV,
        site_id=SITE,
        max_cost=100,
    )


def _bind(book: BindingBook) -> None:
    """Every kind of change: register, two starts, a consume, a refused allocation, a
    void approval, an advanced epoch."""
    book.register(_approval())
    book.start(_request("run-1", "plan-1"), now=NOW, current_epoch=5, run_recovering=False)
    book.start(_request("run-2", "plan-2"), now=NOW, current_epoch=5, run_recovering=False)
    book.consume("run-1")
    book.allocation_refused("run-2")
    book.register(_approval("appr-2", 5, "plan-9"))
    book.void_approval("appr-2")
    book.advance_epoch(6)


def _book_view(book: BindingBook) -> tuple[object, ...]:
    approvals = {b.approval_id for b in book.bindings()}
    return book.bindings(), tuple(sorted((a, book.approval(a)) for a in approvals))


def _every_kind() -> tuple[SignedEntry, ...]:
    """One record of every kind of the ledger (G02 and later), chained and signed. The
    store keeps records; what they mean is the ledger's (not folded here)."""
    signer = p1_signer()
    resume = owner_signer().sign(
        month_resume_message(ledger_id=LEDGER_ID, month=DEC, stop_no=1, stop_hash=WH)
    )
    bodies: list[AnyBody] = [
        FirstStartRecord(start_id=START_ID),
        EnvelopeOpen(envelope_id="envl-1", env_id=ENV, month=DEC, amount=300, monthly_cap=300),
        Allocate(
            alloc_id="alloc-1",
            run_plan_id="plan-1",
            run_id="run-1",
            env_id=ENV,
            month=DEC,
            amount_max=100,
        ),
        CallHold(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=10),
        Charge(alloc_id="alloc-1", charge_id="c-1", actual_confirmed=10, pending_unknown=0),
        HoldNextMonth(
            hold_id="hn-1", alloc_id="alloc-1", month="2027-01", call_id="call-1", amount=5
        ),
        HoldSettle(hold_id="hn-1", settle_id="s-1", kept=0),
        UsageFloor(month=DEC, floor=400, witness_seq=3, witness_hash=WH),
        MonthStop(month=DEC, stop_no=1, reason="OVER_MONTH_CAP", cause_seq=8),
        MonthResume(
            ledger_id=LEDGER_ID, month=DEC, stop_no=1, stop_hash=WH, owner_signature=resume
        ),
        AllocationSeal(alloc_id="alloc-1", witness_seq=3, witness_hash=WH),
        Release(alloc_id="alloc-1", release_id="r-1", release_amount=0),
        EnvelopeClose(envelope_id="envl-1"),
        AppliedRestore(witness_seq=3, witness_hash=WH, start_id=START_ID),
    ]
    entries: list[SignedEntry] = []
    for body in bodies:
        previous = entry_hash(entries[-1]) if entries else GENESIS_HASH
        entries.append(seal(seq=len(entries) + 1, prev_hash=previous, body=body, signer=signer))
    return tuple(entries)


def _fill(folder: P1Folder, entries: tuple[SignedEntry, ...]) -> None:
    for entry in entries:
        result = folder.ledger_store.append_conditional(entry, entry.seq - 1)
        assert result.status is AppendStatus.APPENDED


def _lines(path: Path, name: str = LEDGER) -> list[bytes]:
    return (path / name).read_bytes().splitlines(keepends=True)


def _write(path: Path, name: str, data: bytes) -> None:
    target = path / name
    target.write_bytes(data)
    target.chmod(0o600)


# ---------------------------------------------------------------- 1. the folder


def test_the_path_is_absolute_without_dot_dot_or_a_symlink(tmp_path: Path) -> None:
    path = _path(tmp_path)
    assert _reason(lambda: _open(Path("p1"))) == "BAD_PATH"
    assert _reason(lambda: _open(path / ".." / "p1")) == "BAD_PATH"
    (tmp_path / "link").symlink_to(path)
    assert _reason(lambda: _open(tmp_path / "link")) == "SYMLINK_IN_PATH"
    (tmp_path / "up").symlink_to(tmp_path)
    assert _reason(lambda: _open(tmp_path / "up" / "p1")) == "SYMLINK_IN_PATH"
    assert _reason(lambda: _open(tmp_path / "none")) == "DIR_UNAVAILABLE"
    with _open(path) as folder:
        assert folder.was_empty


def test_the_open_does_not_follow_a_symlink_put_there_after_the_path_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The symlink swapped in between the path check and the open: the open itself
    does not follow it (the check is shown blind here)."""
    path = _path(tmp_path)
    (tmp_path / "link").symlink_to(path)
    monkeypatch.setattr(os.path, "realpath", os.path.normpath)
    assert _reason(lambda: _open(tmp_path / "link")) == "DIR_UNAVAILABLE"


def test_the_folder_is_p1s_own_with_mode_0700(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _path(tmp_path)
    with monkeypatch.context() as m:  # the folder seen as another user's
        me = os.geteuid()
        m.setattr(os, "geteuid", lambda: me + 4242)
        assert _reason(lambda: _open(path)) == "DIR_NOT_PRIVATE"
    for mode in (0o750, 0o701, 0o500, 0o1700):
        path.chmod(mode)
        assert _reason(lambda: _open(path)) == "DIR_NOT_PRIVATE"
    path.chmod(0o700)
    _open(path).close()


def _parent_seen_as(monkeypatch: pytest.MonkeyPatch, *, uid: int, mode: int) -> None:
    """The real parent (``..`` of the opened folder) as another owner or mode."""
    real = os.stat

    def stat(name: Any, *args: Any, **kw: Any) -> os.stat_result:
        info = real(name, *args, **kw)
        if name != "..":
            return info
        fields = list(info)
        fields[0] = (info.st_mode & ~0o7777) | mode
        fields[4] = uid
        return os.stat_result(fields)

    monkeypatch.setattr(os, "stat", stat)


@pytest.mark.parametrize(
    ("uid", "mode", "reason"),
    [
        ("self", 0o700, None),
        ("self", 0o755, None),
        (0, 0o755, None),
        (0, 0o1777, None),  # /tmp: root's and sticky
        ("self", 0o1777, None),
        ("self", 0o770, "PARENT_NOT_PRIVATE"),
        ("self", 0o702, "PARENT_NOT_PRIVATE"),
        (0, 0o777, "PARENT_NOT_PRIVATE"),
        ("other", 0o755, "PARENT_NOT_PRIVATE"),
        ("other", 0o1777, "PARENT_NOT_PRIVATE"),  # sticky, but another user's
    ],
)
def test_the_real_parent_is_p1s_or_roots_and_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, uid: Any, mode: int, reason: str | None
) -> None:
    path = _path(tmp_path)
    me = os.geteuid()
    owner = {"self": me, "other": me + 4242}.get(uid, uid)
    if owner == 0 and me != 0:
        owner = 0
    _parent_seen_as(monkeypatch, uid=owner, mode=mode)
    if reason is None:
        _open(path).close()
    else:
        assert _reason(lambda: _open(path)) == reason


def test_the_parent_checked_is_the_real_one_not_the_one_the_path_names(tmp_path: Path) -> None:
    """The path names a closed parent; the folder really sits in an open one (it was
    moved there and a bind mount is not needed: the folder's own ``..`` is read)."""
    open_parent = tmp_path / "open"
    open_parent.mkdir()
    open_parent.chmod(0o777)
    path = _path(open_parent)
    try:
        assert _reason(lambda: _open(path)) == "PARENT_NOT_PRIVATE"
    finally:
        open_parent.chmod(0o700)


def test_one_holder_at_a_time(tmp_path: Path) -> None:
    path = _path(tmp_path)
    first = _open(path)
    assert _reason(lambda: _open(path)) == "FOLDER_IN_USE"
    first.close()
    with _open(path) as again:
        # made the first time (the marks and folder.json): G18, a restart from then on
        assert not again.was_empty
        assert again.start.kind == "RESTART"
    first.close()  # twice is nothing
    assert _reason(first.checkpoint.load) == "CLOSED"
    with pytest.raises(StoreReadError, match="CLOSED"):
        first.ledger_store.read(1)
    assert _reason(first.binding_book.bindings) == "CLOSED"


def test_the_folder_holds_only_its_own_names(tmp_path: Path) -> None:
    path = _path(tmp_path)
    _open(path).close()
    assert sorted(p.name for p in path.iterdir()) == sorted(
        [FOLDER, LEDGER_HEAD, BINDINGS_HEAD, USES_HEAD]
    )  # G19: no ".lock" (the lock is on the folder itself); G23: the uses' head
    _write(path, "notes.txt", b"x")
    assert _reason(lambda: _open(path)) == "UNKNOWN_ENTRY"
    (path / "notes.txt").unlink()
    (path / "sub").mkdir()
    assert _reason(lambda: _open(path)) == "UNKNOWN_ENTRY"
    (path / "sub").rmdir()
    _write(path, f".{LEDGER_HEAD}.tmp", b"left by a save that failed")
    _open(path).close()


def test_folder_json_names_the_ledger(tmp_path: Path) -> None:
    path = _path(tmp_path)
    _open(path).close()
    assert (
        _reason(lambda: P1Folder(path, ledger_id="ledger-other", witness=_Marks()))
        == "OTHER_LEDGER"
    )
    # the head marks are this ledger's; only folder.json names another
    _write(path, FOLDER, b'{"kind":"p1-folder","ledger_id":"ledger-other","v":1}')
    assert _reason(lambda: _open(path)) == "OTHER_LEDGER"
    for broken in (b"{}", b"not json", b'{"kind":"p1-folder","ledger_id":"x","v":2}'):
        _write(path, FOLDER, broken)
        assert _reason(lambda: _open(path)) == "FOLDER_BROKEN"


def test_records_without_the_folders_own_file_are_refused(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        _fill(folder, _every_kind()[:2])
    (path / FOLDER).unlink()
    assert _reason(lambda: _open(path)) == "NOT_MADE"


def test_a_made_folder_needs_both_head_marks(tmp_path: Path) -> None:
    path = _path(tmp_path)
    _open(path).close()
    (path / BINDINGS_HEAD).unlink()
    assert _reason(lambda: _open(path)) == "HEAD_MISSING"


# ---------------------------------------------------------------- 2. read back


def test_every_kind_of_record_is_read_back_as_written(tmp_path: Path) -> None:
    path = _path(tmp_path)
    entries = _every_kind()
    assert len({e.body.kind for e in entries}) == 14
    with _open(path) as folder:
        _fill(folder, entries)
        assert folder.ledger_store.read(1) == entries
    with _open(path) as again:
        assert again.ledger_store.read(1) == entries
        assert again.ledger_store.read(5) == entries[4:]
        assert again.ledger_store.head_seq == 14
    lines = _lines(path)
    assert len(lines) == 14
    assert all(line.endswith(b"\n") for line in lines)


def test_the_ledger_read_back_answers_as_the_ledger_in_memory(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        assert folder.start.kind == "FIRST"
        ledger = _ledger(folder)
        _spend(ledger)
        before = ledger.state()
    twin = FakeSpendStore()
    with _open(path) as again:
        assert again.start.kind == "RESTART"
        reread = _ledger(again)
        state = reread.state()
        twin.entries.extend(again.ledger_store.read(1))
    in_memory = SpendLedger(
        store=twin,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.restart(),
    ).state()
    for other in (before, in_memory):
        assert state.to_checkpoint_body() == other.to_checkpoint_body()
    # alloc-1 released at 15; alloc-2 still open counts its whole 100
    assert state.month_usage(DEC) == before.month_usage(DEC) == 15 + 100
    view = state.allocation("alloc-2")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown) == (25, 5)


def test_the_checkpoint_is_kept_and_read_after_the_restart(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        _spend(_ledger(folder))
        saved = (path / CHECKPOINT).read_bytes()
    with _open(path) as again:
        assert again.checkpoint.load() == saved
        store = again.ledger_store
        reads: list[int] = []
        real = store.read

        def counting(from_seq: int) -> tuple[SignedEntry, ...]:
            reads.append(from_seq)
            return real(from_seq)

        store.read = counting  # type: ignore[method-assign]
        _ledger(again).state()
        assert reads == [store.head_seq]  # read on from P1's mark, not from seq 1


def test_the_binding_book_is_read_back(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        book = folder.binding_book
        _bind(book)
        before = _book_view(book)
        assert book.head_seq == 8
    plain = BindingBook()
    _bind(plain)
    assert _book_view(plain) == before
    with _open(path) as again:
        reread = again.binding_book
        assert _book_view(reread) == before
        states = {b.run_plan_id: b.state for b in reread.bindings()}
        assert states == {
            "plan-1": BindingState.CONSUMED,
            "plan-2": BindingState.VOID,
            "plan-3": BindingState.VOID,
            "plan-9": BindingState.VOID,
        }
        # the book goes on from there: the refused plan comes again in a new approval
        reread.register(_approval("appr-3", 6, "plan-2"))
        with pytest.raises(SpendRefusedError, match="EPOCH_STALE"):
            reread.register(_approval("appr-4", 5, "plan-7"))
    with _open(path) as third:
        assert third.binding_book.binding_for_plan("plan-2") is not None
        assert third.binding_book.head_seq == 9


def test_a_refused_change_and_a_resume_write_nothing(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        book = folder.binding_book
        book.register(_approval())
        book.start(_request("run-1", "plan-1"), now=NOW, current_epoch=5, run_recovering=False)
        size = (path / BINDINGS).stat().st_size
        with pytest.raises(SpendRefusedError, match="APPROVAL_EXISTS"):
            book.register(_approval())
        with pytest.raises(SpendRefusedError, match="NOT_BOUND"):
            book.consume("run-9")
        decision = book.start(
            _request("run-1", "plan-1"), now=NOW, current_epoch=5, run_recovering=True
        )
        assert decision.kind is StartKind.RESUME
        book.retry("run-1", now=NOW, current_epoch=5)
        book.check_call("run-1", current_epoch=5, now=NOW)
        assert (path / BINDINGS).stat().st_size == size
        assert book.head_seq == 2


def test_the_witness_mark_is_only_raised(tmp_path: Path) -> None:
    path = _path(tmp_path)
    one, two = HeadMark(seq=1, record_hash=WH), HeadMark(seq=2, record_hash=WH)
    with _witness(path) as folder:  # G18: in a folder of its own
        assert folder.mark() is None
        folder.raise_mark(two)
        assert _reason(lambda: folder.raise_mark(one)) == "MARK_LOWERED"
        other = HeadMark(seq=2, record_hash="sha256:" + "8" * 64)
        assert _reason(lambda: folder.raise_mark(other)) == "MARK_FORKED"
        assert folder.stopped is None  # refused before anything was written
        before = (path / WITNESS_HEAD).stat().st_mtime_ns, (path / WITNESS_HEAD).stat().st_ino
        folder.raise_mark(two)  # the same again: nothing written
        after = (path / WITNESS_HEAD).stat().st_mtime_ns, (path / WITNESS_HEAD).stat().st_ino
        assert before == after
    with _witness(path) as again:
        assert again.mark() == two


@pytest.mark.parametrize(
    "broken",
    [
        b"",
        b"[]",
        b'{"kind":"witness-head","ledger_id":"ledger-g11-1","record_hash":"h","seq":0,"v":1}',
        b'{"kind":"witness-head","ledger_id":"ledger-g11-1","record_hash":"h","seq":true,"v":1}',
        b'{"kind":"witness-head","ledger_id":"ledger-g11-1","record_hash":7,"seq":1,"v":1}',
        b'{"kind":"ledger","ledger_id":"ledger-g11-1","record_hash":"h","seq":1,"v":1}',
        b'{"kind":"witness-head","ledger_id":"ledger-g11-1","record_hash":"h","seq":1,"v":2}',
        b'{"kind": "witness-head","ledger_id":"ledger-g11-1","record_hash":"h","seq":1,"v":1}',
    ],
)
def test_a_witness_mark_not_of_its_form_is_refused(tmp_path: Path, broken: bytes) -> None:
    path = _path(tmp_path)
    _witness(path).close()
    _write(path, WITNESS_HEAD, broken)
    assert _reason(lambda: _witness(path)) == "WITNESS_MARK_BROKEN"


def test_a_witness_mark_of_another_ledger_is_refused(tmp_path: Path) -> None:
    path = _path(tmp_path)
    _witness(path).close()
    with WitnessFolder(_path(tmp_path, "other"), ledger_id="ledger-other") as other:
        other.raise_mark(HeadMark(seq=1, record_hash=WH))
        shutil.copy(other.path / WITNESS_HEAD, path / WITNESS_HEAD)
    assert _reason(lambda: _witness(path)) == "OTHER_LEDGER"


# ---------------------------------------------------------------- 3. the start


def test_a_first_start_only_on_an_empty_folder(tmp_path: Path) -> None:
    for name, act in (
        ("ledger", lambda f: _fill(f, _every_kind()[:1])),
        ("bindings", lambda f: f.binding_book.register(_approval())),
        ("checkpoint", lambda f: f.checkpoint.save(b"{}")),
    ):
        path = _path(tmp_path, name)
        with _open(path) as folder:
            assert folder.was_empty
            assert folder.start.kind == "FIRST"
            act(folder)
        with _open(path) as again:
            assert not again.was_empty, name
            assert again.start.kind == "RESTART"
            assert again.start.restore_pending
    # G18: the folder holds nothing, but the witness mark store holds a mark
    path = _path(tmp_path, "witness")
    marks = _Marks(HeadMark(seq=1, record_hash=WH))
    with _open(path, marks) as folder:
        assert folder.was_empty
        assert folder.start.kind == "RESTART"


def test_a_ledger_read_back_gives_nothing_before_its_restore_is_applied(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        _spend(_ledger(folder))
    with _open(path) as again:
        ledger = _ledger(again)
        assert ledger.restore_pending
        with pytest.raises(SpendRefusedError, match="RESTORE_NOT_APPLIED"):
            ledger.hold_call(alloc_id="alloc-2", hold_id="h-9", month=DEC, amount=1)
        with pytest.raises(SpendRefusedError, match="NOT_FIRST_START"):
            ledger.record_first_start()
        # a handle that claims a first start on it gives nothing either (G16)
        claimed = _ledger(again, LedgerStart.first())
        with pytest.raises(SpendRefusedError, match="NOT_FIRST_START"):
            claimed.hold_call(alloc_id="alloc-2", hold_id="h-9", month=DEC, amount=1)
        ledger.apply_restore(
            witness_seq=1,
            witness_hash=WH,
            usage_floor={},
            void_envelopes=frozenset({"envl-1"}),
        )
        assert not _pending(ledger)
        assert again.ledger_store.read(1)[-1].body.kind == "RESTORE_APPLIED"


def test_an_init_cut_short_is_a_restart(tmp_path: Path) -> None:
    """G18 (was: an empty folder): the head marks were written, ``folder.json`` not yet.
    A mark is there, so the folder is not empty: it is made to the end and opened in a
    restart."""
    path = _path(tmp_path)
    _open(path).close()
    (path / FOLDER).unlink()
    with _open(path) as folder:
        assert not folder.was_empty
        assert folder.start.kind == "RESTART"
    assert (path / FOLDER).exists()


# ---------------------------------------------------------------- 4. changed files


def _ledger_folder(tmp_path: Path, name: str = "p1") -> Path:
    path = _path(tmp_path, name)
    with _open(path) as folder:
        _spend(_ledger(folder))
    return path


def test_a_line_taken_out_moved_or_changed_is_refused(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path)
    good = _lines(path)
    cases = {
        "last out": good[:-1],
        "middle out": good[:3] + good[4:],
        "swapped": [*good[:2], good[3], good[2], *good[4:]],
        "doubled": good + good[-1:],
        "first out": good[1:],
    }
    for name, lines in cases.items():
        _write(path, LEDGER, b"".join(lines))
        assert _reason(lambda: _open(path)) in {"CHAIN_BROKEN", "HEAD_MISMATCH"}, name
    _write(path, LEDGER, b"".join(good[:-1]))
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"  # a valid chain, one short
    changed = good[-1].replace(b'"actual_confirmed":25', b'"actual_confirmed":5')
    _write(path, LEDGER, b"".join([*good[:-1], changed]))
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"  # its hash is not the mark's
    changed = good[2].replace(b'"amount_max":100', b'"amount_max":900')
    assert changed != good[2]
    _write(path, LEDGER, b"".join([*good[:2], changed, *good[3:]]))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"  # the next line names its hash
    _write(path, LEDGER, b"".join(good))
    with _open(path) as folder:
        assert _used(_ledger(folder)) == 15 + 100


@pytest.mark.parametrize(
    "change",
    [
        lambda line: line.replace(b'":', b'": ', 1),  # not canonical
        lambda line: b"{" + line[1:].replace(b"}", b',"x":1}', 1),  # another field
        lambda line: b"[1]\n",  # not a record
        lambda line: b"\n",  # an empty line
        lambda line: line.replace(b'"seq":2', b'"seq":3'),  # out of order
    ],
)
def test_a_line_not_of_its_form_is_refused(tmp_path: Path, change: Any) -> None:
    path = _ledger_folder(tmp_path)
    good = _lines(path)
    _write(path, LEDGER, b"".join([good[0], change(good[1]), *good[2:]]))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


def test_a_record_with_another_seq_is_refused_though_it_names_the_last_hash(
    tmp_path: Path,
) -> None:
    path = _path(tmp_path)
    first = _every_kind()[0]
    jumped = seal(
        seq=5, prev_hash=entry_hash(first), body=_every_kind()[1].body, signer=p1_signer()
    )
    _open(path).close()
    lines = [p1_folder.canonical(e.model_dump(mode="json")) + b"\n" for e in (first, jumped)]
    _write(path, LEDGER, b"".join(lines))
    _write(path, LEDGER_HEAD, folder_mark(2, entry_hash(jumped)))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


def test_a_key_used_twice_is_refused(tmp_path: Path) -> None:
    path = _path(tmp_path)
    signer = p1_signer()
    first = seal(
        seq=1, prev_hash=GENESIS_HASH, body=FirstStartRecord(start_id=START_ID), signer=signer
    )
    again = seal(seq=2, prev_hash=entry_hash(first), body=first.body, signer=signer)
    _open(path).close()
    lines = [p1_folder.canonical(e.model_dump(mode="json")) + b"\n" for e in (first, again)]
    _write(path, LEDGER, b"".join(lines))
    _write(
        path,
        LEDGER_HEAD,
        p1_folder.canonical(
            {"v": 1, "kind": "ledger", "ledger_id": LEDGER_ID, "seq": 2, "hash": entry_hash(again)}
        ),
    )
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


def test_only_a_last_line_cut_off_is_dropped(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path)
    good = _lines(path)
    with _open(path) as folder:
        before = _ledger(folder).state().to_checkpoint_body()
    # the next record was being written when the process ended: half a line
    _write(path, LEDGER, b"".join(good) + good[-1][: len(good[-1]) // 2])
    with _open(path) as folder:
        assert (path / LEDGER).read_bytes() == b"".join(good)  # cut back to the line end
        assert _ledger(folder).state().to_checkpoint_body() == before
    # a whole line without its end is cut off too
    _write(path, LEDGER, b"".join(good) + good[-1][:-1])
    with _open(path) as folder:
        assert folder.ledger_store.head_seq == len(good)
    # but a confirmed line cut off is not a line being written: the mark names it
    _write(path, LEDGER, b"".join(good[:-1]) + good[-1][:-1])
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"


def test_a_record_written_before_its_mark_is_kept_and_the_mark_raised(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path)
    entries = _entries_of(path)
    mark = (path / LEDGER_HEAD).read_bytes()
    # as if the process ended after the last record and before its mark
    _write(path, LEDGER_HEAD, folder_mark(len(entries) - 1, entry_hash(entries[-2])))
    with _open(path) as again:
        assert again.ledger_store.read(1) == tuple(entries)
        assert (path / LEDGER_HEAD).read_bytes() == mark  # raised to the record
    # two records past the mark are not a crash
    _write(path, LEDGER_HEAD, folder_mark(len(entries) - 2, entry_hash(entries[-3])))
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"
    # nor is a mark ahead of the file
    _write(path, LEDGER_HEAD, folder_mark(len(entries) + 1, entry_hash(entries[-1])))
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"


def folder_mark(seq: int, record_hash: str, kind: str = "ledger") -> bytes:
    document = {"v": 1, "kind": kind, "ledger_id": LEDGER_ID, "seq": seq, "hash": record_hash}
    return p1_folder.canonical(document)


def _entries_of(path: Path) -> list[SignedEntry]:
    return [SignedEntry.model_validate_json(line) for line in _lines(path)]


@pytest.mark.parametrize(
    "broken",
    [
        b"",
        b'{"hash":"x","kind":"ledger","ledger_id":"ledger-g11-1","seq":-1,"v":1}',
        b'{"hash":"x","kind":"ledger","ledger_id":"ledger-g11-1","seq":false,"v":1}',
        b'{"hash":1,"kind":"ledger","ledger_id":"ledger-g11-1","seq":1,"v":1}',
        b'{"hash":"x","kind":"bindings","ledger_id":"ledger-g11-1","seq":1,"v":1}',
        b'{"hash":"x","kind":"ledger","ledger_id":"ledger-g11-1","seq":1,"v":1,"w":1}',
        b'{"hash":"x","kind":"ledger","ledger_id":"ledger-g11-1","seq":1,"v":0}',
    ],
)
def test_a_head_mark_not_of_its_form_is_refused(tmp_path: Path, broken: bytes) -> None:
    path = _ledger_folder(tmp_path)
    _write(path, LEDGER_HEAD, broken)
    assert _reason(lambda: _open(path)) == "HEAD_BROKEN"


def test_an_older_copy_of_the_file_is_refused(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        ledger = _ledger(folder)
        _spend(ledger)
        old_file = (path / LEDGER).read_bytes()
        old_mark = (path / LEDGER_HEAD).read_bytes()
        ledger.charge(alloc_id="alloc-2", charge_id="c-3", actual_confirmed=60, pending_unknown=0)
    _write(path, LEDGER, old_file)  # the file alone
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"
    _write(path, LEDGER_HEAD, old_mark)  # the file and its mark: P1's checkpoint knows more
    with _open(path) as folder:
        with pytest.raises(SpendIntegrityError) as exc:
            _ledger(folder).state()
        assert exc.value.reason == "MARK_MISSING"


def test_a_file_of_another_ledger_is_refused(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path)
    other = _ledger_folder(tmp_path, "other")  # the same ledger id, another first start
    shutil.copy(other / LEDGER, path / LEDGER)
    assert _reason(lambda: _open(path)) == "HEAD_MISMATCH"
    shutil.copy(other / LEDGER_HEAD, path / LEDGER_HEAD)
    # both files of the other: P1's checkpoint is not theirs
    with _open(path) as folder, pytest.raises(SpendIntegrityError):
        _ledger(folder).state()
    stranger = _path(tmp_path, "stranger")
    with P1Folder(stranger, ledger_id="ledger-other", witness=_Marks()) as folder:
        _fill(folder, _every_kind()[:3])
    shutil.copy(stranger / LEDGER_HEAD, path / LEDGER_HEAD)
    assert _reason(lambda: _open(path)) == "OTHER_LEDGER"


def test_a_hard_link_or_a_symlink_is_refused(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path)
    os.link(path / LEDGER, tmp_path / "second-name")
    assert _reason(lambda: _open(path)) == "LINKED"
    (tmp_path / "second-name").unlink()
    _open(path).close()
    (path / CHECKPOINT).rename(tmp_path / "elsewhere")
    (path / CHECKPOINT).symlink_to(tmp_path / "elsewhere")
    assert _reason(lambda: _open(path)) == "OPEN_FAILED"  # every file is checked at open
    (path / CHECKPOINT).unlink()
    (tmp_path / "elsewhere").rename(path / CHECKPOINT)
    (path / LEDGER).chmod(0o640)
    assert _reason(lambda: _open(path)) == "NOT_PRIVATE"
    (path / LEDGER).chmod(0o600)
    (path / BINDINGS).mkdir()
    assert _reason(lambda: _open(path)) == "NOT_A_FILE"


def test_a_file_above_the_limit_is_refused(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path)
    size = (path / LEDGER).stat().st_size
    assert _reason(lambda: _open(path, max_bytes=size - 1)) == "TOO_LARGE"
    _open(path, max_bytes=size).close()


def test_a_binding_line_taken_out_brings_no_binding_back(tmp_path: Path) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        _bind(folder.binding_book)
    good = _lines(path, BINDINGS)
    for lines in (good[:-1], good[:3] + good[4:], [good[1], good[0], *good[2:]]):
        _write(path, BINDINGS, b"".join(lines))
        assert _reason(lambda: _open(path)) in {"HEAD_MISMATCH", "CHAIN_BROKEN"}
    # the consume of run-1 taken out with its mark lowered: the chain still fails
    # (the lines after it name its hash)
    _write(path, BINDINGS, b"".join(good[:3] + good[4:]))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(op="restore"),
        lambda d: d["args"].update(extra=1),
        lambda d: d.update(args=[]),
        lambda d: d.update(seq=True),
        lambda d: d.update(seq=3),  # a seq skipped
        lambda d: d.update(prev=GENESIS_HASH),  # not joined to the line before
        lambda d: d.update(v=2),
        lambda d: d["args"].update(now="2026-12-10T12:00:00"),  # no offset
        lambda d: d["args"].update(now="2026-12-10 12:00:00+00:00"),  # not its own form
        lambda d: d["args"].update(current_epoch=True),
        lambda d: d["args"].update(run_recovering=0),
        lambda d: d["args"].update(request={}),
    ],
)
def test_a_binding_line_not_of_its_form_is_refused(tmp_path: Path, change: Any) -> None:
    path = _path(tmp_path)
    with _open(path) as folder:
        folder.binding_book.register(_approval())
        folder.binding_book.start(
            _request("run-1", "plan-1"), now=NOW, current_epoch=5, run_recovering=False
        )
    lines = _lines(path, BINDINGS)
    document = p1_folder._parse(lines[1].rstrip(b"\n"))
    change(document)
    line = p1_folder.canonical(document)
    _write(path, BINDINGS, lines[0] + line + b"\n")
    _write(path, BINDINGS_HEAD, folder_mark(2, p1_folder._bindings_hash(line), "bindings"))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


def test_a_binding_line_that_the_book_refuses_is_refused(tmp_path: Path) -> None:
    """A change written to the file only if the book took it; one it refuses on replay
    was not written by P1."""
    path = _path(tmp_path)
    with _open(path) as folder:
        folder.binding_book.consume  # noqa: B018 (the book is there)
    line = p1_folder.canonical(
        {"v": 1, "seq": 1, "prev": GENESIS_HASH, "op": "consume", "args": {"run_id": "run-1"}}
    )
    _write(path, BINDINGS, line + b"\n")
    _write(path, BINDINGS_HEAD, folder_mark(1, p1_folder._bindings_hash(line), "bindings"))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


def test_a_true_is_not_taken_for_an_epoch(tmp_path: Path) -> None:
    path = _path(tmp_path)
    _open(path).close()
    line = p1_folder.canonical(
        {"v": 1, "seq": 1, "prev": GENESIS_HASH, "op": "advance_epoch", "args": {"new_epoch": True}}
    )
    _write(path, BINDINGS, line + b"\n")
    _write(path, BINDINGS_HEAD, folder_mark(1, p1_folder._bindings_hash(line), "bindings"))
    assert _reason(lambda: _open(path)) == "CHAIN_BROKEN"


# ---------------------------------------------------------------- write failures


def test_a_record_not_next_in_the_chain_is_not_written(tmp_path: Path) -> None:
    path = _path(tmp_path)
    entries = _every_kind()
    with _open(path) as folder:
        _fill(folder, entries[:2])
        store = folder.ledger_store
        skipped = seal(
            seq=4, prev_hash=entry_hash(entries[1]), body=entries[3].body, signer=p1_signer()
        )
        with pytest.raises(StoreWriteError, match="NOT_NEXT"):
            store.append_conditional(skipped, 2)
        unjoined = seal(seq=3, prev_hash=WH, body=entries[2].body, signer=p1_signer())
        with pytest.raises(StoreWriteError, match="NOT_NEXT"):
            store.append_conditional(unjoined, 2)
        assert store.append_conditional(entries[2], 1).status is AppendStatus.HEAD_MOVED
        dup = store.append_conditional(entries[1], 2)
        assert (dup.status, dup.existing) == (AppendStatus.DUPLICATE, entries[1])
        assert store.head_seq == 2
    with _open(path) as again:
        assert again.ledger_store.read(1) == entries[:2]


def test_a_file_changed_under_p1_is_not_appended_to(tmp_path: Path) -> None:
    path = _path(tmp_path)
    entries = _every_kind()
    with _open(path) as folder:
        _fill(folder, entries[:2])
        with (path / LEDGER).open("ab") as f:
            f.write(b"x\n")
        with pytest.raises(StoreWriteError, match="CHANGED"):
            folder.ledger_store.append_conditional(entries[2], 2)
        # G18: the folder stops; opened again, the change is found
        assert folder.stopped == "CHANGED"
        with pytest.raises(StoreReadError, match="STOPPED"):
            folder.ledger_store.read(1)
    with pytest.raises(P1FolderError, match="CHAIN_BROKEN"):
        _open(path)


@pytest.mark.parametrize(
    ("fail_at", "error", "landed"),
    [
        (1, StoreWriteError, False),  # the open
        (2, StoreOutcomeUnknownError, False),  # the write
        (3, StoreOutcomeUnknownError, True),  # the fsync: the line is in the file
        (9, StoreOutcomeUnknownError, True),  # the mark's rename (HEAD_NOT_RAISED)
    ],
)
def test_a_write_that_fails_says_whether_it_may_have_landed(
    tmp_path: Path, fail_at: int, error: type[Exception], landed: bool
) -> None:
    """G18: after either error the folder stops (nothing more is read or written in this
    process); opened again, it reads what is in the file."""
    path = _path(tmp_path)
    entries = _every_kind()
    ops = CrashOps(path)
    with _open(path, ops=ops) as folder:
        _fill(folder, entries[:2])
        store = folder.ledger_store
        ops.arm(fail_at=fail_at)
        with pytest.raises(error):
            store.append_conditional(entries[2], 2)
        ops.arm()
        assert folder.stopped is not None
        with pytest.raises(StoreReadError, match="STOPPED"):
            store.read(1)
        with pytest.raises(StoreWriteError, match="STOPPED"):
            store.append_conditional(entries[2], 2)
        assert _reason(folder.binding_book.bindings) == "STOPPED"
        assert _reason(folder.checkpoint.load) == "STOPPED"
        assert _reason(lambda: folder.checkpoint.save(b"{}")) == "STOPPED"
        assert _reason(folder.copy) == "STOPPED"
    with _open(path) as again:
        assert again.stopped is None
        assert again.ledger_store.read(1) == entries[: 3 if landed else 2]


def test_a_binding_change_that_fails_changes_nothing(tmp_path: Path) -> None:
    path = _path(tmp_path)
    ops = CrashOps(path)
    with _open(path, ops=ops) as folder:
        book = folder.binding_book
        book.register(_approval())
        ops.arm(fail_at=1)
        assert (
            _reason(
                lambda: book.start(
                    _request("run-1", "plan-1"), now=NOW, current_epoch=5, run_recovering=False
                )
            )
            == "WRITE_FAILED"
        )
        # G18: the folder stops; the book answers nothing until it is opened again
        assert folder.stopped is not None
        assert _reason(lambda: book.binding_for_plan("plan-1")) == "STOPPED"
        assert _reason(lambda: book.consume("run-1")) == "STOPPED"
        with pytest.raises(StoreReadError, match="STOPPED"):
            folder.ledger_store.read(1)
    for fail_at in (2, 3):  # the write (nothing lands), the fsync (the line is there)
        with _open(path, ops=ops) as folder:
            book = folder.binding_book
            binding = book.binding_for_plan("plan-1")
            assert binding is not None
            assert binding.state is BindingState.AVAILABLE  # nothing landed before
            ops.arm(fail_at=fail_at)
            assert (
                _reason(
                    lambda: book.start(  # noqa: B023 (called at once)
                        _request("run-1", "plan-1"),
                        now=NOW,
                        current_epoch=5,
                        run_recovering=False,
                    )
                )
                == "WRITE_OUTCOME_UNKNOWN"
            )
            ops.arm()
            assert _reason(lambda: book.binding_for_plan("plan-1")) == "STOPPED"  # noqa: B023
    with _open(path) as again:  # the line written before its fsync failed is read back
        binding = again.binding_book.binding_for_plan("plan-1")
        assert binding is not None
        assert binding.state is BindingState.BOUND


def test_a_checkpoint_or_a_mark_that_cannot_be_written_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _path(tmp_path)
    ops = CrashOps(path)
    with _open(path, ops=ops) as folder:
        monkeypatch.setattr(p1_folder, "MAX_FILE_BYTES", 10)
        assert _reason(lambda: folder.checkpoint.save(b"x" * 11)) == "TOO_LARGE"
        assert _stop_reason(folder) is None  # refused before anything was written
        folder.checkpoint.save(b"x" * 10)
        assert (path / CHECKPOINT).read_bytes() == b"x" * 10
        monkeypatch.undo()
        ops.arm(fail_at=2)  # the temporary file
        assert _reason(lambda: folder.checkpoint.save(b"{}")) == "WRITE_FAILED"
        assert folder.stopped == "WRITE_FAILED"  # G18
        ops.arm()
    assert (path / CHECKPOINT).read_bytes() == b"x" * 10  # the old one stays
    second = _path(tmp_path, "second")
    ops = CrashOps(second)
    with _open(second, ops=ops) as folder:
        folder.ledger_store.append_conditional(_every_kind()[0], 0)
        ops.arm(fail_at=1)  # the ledger's checkpoint after it read the record
        with pytest.raises(SpendStoreError, match="CHECKPOINT_UNAVAILABLE"):
            _ledger(folder, LedgerStart.first()).state()
        ops.arm()
        assert folder.stopped == "WRITE_FAILED"
    witness = _path(tmp_path, "witness")
    wops = CrashOps(witness)
    mark = HeadMark(seq=1, record_hash=WH)
    with _witness(witness, ops=wops) as marks:
        wops.arm(fail_at=5)
        assert _reason(lambda: marks.raise_mark(mark)) == "WRITE_FAILED"
        wops.arm()
        assert marks.stopped == "WRITE_FAILED"
        assert _reason(marks.mark) == "STOPPED"
        assert _reason(lambda: marks.raise_mark(mark)) == "STOPPED"
    with _witness(witness) as again:
        assert again.mark() in (None, mark)  # the rename landed or not


# ---------------------------------------------------------------- 5. crashes


def _crash_each_call(
    tmp_path: Path,
    prepare: Callable[[P1Folder], object],
    act: Callable[[P1Folder], object],
    check: Callable[[P1Folder, object], None],
) -> list[str]:
    """Run ``act`` once to count its calls, then for each call k and both endings (the
    process ends: the writes stay; the power is cut: the writes not fsynced are lost),
    end it just before call k (and once after the last), and read the folder back."""
    count = _path(tmp_path, "count")
    ops = CrashOps(count)
    with _open(count, ops=ops) as folder:
        prepare(folder)
        ops.arm()
        act(folder)
        calls = list(ops.calls)
    assert calls
    for k in range(1, len(calls) + 2):
        for cut in (False, True):
            path = _path(tmp_path, f"k{k}-{int(cut)}")
            ops = CrashOps(path)
            folder = _open(path, ops=ops)
            try:
                before = prepare(folder)
                ops.arm(stop_at=k)
                if k <= len(calls):
                    with pytest.raises(Crash):
                        act(folder)
                else:
                    act(folder)
            finally:
                folder.close()
            if cut:
                ops.cut_power()
            with _open(path) as again:
                check(again, before)
    return calls


@pytest.mark.parametrize("n", [0, 5])  # the first record (the file is made), a later one
def test_crashes_while_a_ledger_record_is_appended(tmp_path: Path, n: int) -> None:
    entries = _every_kind()

    def prepare(folder: P1Folder) -> None:
        _fill(folder, entries[:n])

    def act(folder: P1Folder) -> None:
        folder.ledger_store.append_conditional(entries[n], n)

    def check(folder: P1Folder, _: object) -> None:
        assert folder.ledger_store.read(1) in {entries[:n], entries[: n + 1]}

    calls = _crash_each_call(tmp_path, prepare, act, check)
    assert calls[:3] == ["open ledger.jsonl", "write ledger.jsonl", "fsync ledger.jsonl"]
    assert (calls[3] == "fsync_dir") == (n == 0)  # the folder too when the file was made
    assert calls[-2:] == ["replace .ledger.head.tmp ledger.head", "fsync_dir"]


def test_crashes_while_the_ledger_charges_never_lower_the_used_amount(tmp_path: Path) -> None:
    def prepare(folder: P1Folder) -> object:
        ledger = _ledger(folder)
        _spend(ledger)
        return _used(ledger)

    def act(folder: P1Folder) -> None:
        ledger = _ledger(folder, LedgerStart.first())
        ledger.charge(alloc_id="alloc-2", charge_id="c-3", actual_confirmed=70, pending_unknown=0)

    def check(folder: P1Folder, before: object) -> None:
        ledger = _ledger(folder)
        assert _used(ledger) in {before, 70 + 15}
        assert isinstance(before, int)
        assert _used(ledger) >= before

    calls = _crash_each_call(tmp_path, prepare, act, check)
    assert "replace .checkpoint.json.tmp checkpoint.json" in calls


def test_crashes_while_a_binding_is_consumed_bring_nothing_back(tmp_path: Path) -> None:
    def prepare(folder: P1Folder) -> None:
        book = folder.binding_book
        book.register(_approval())
        book.start(_request("run-1", "plan-1"), now=NOW, current_epoch=5, run_recovering=False)

    def act(folder: P1Folder) -> None:
        folder.binding_book.consume("run-1")

    def check(folder: P1Folder, _: object) -> None:
        binding = folder.binding_book.binding_for_plan("plan-1")
        assert binding is not None
        assert binding.state in {BindingState.BOUND, BindingState.CONSUMED}
        assert folder.binding_book.head_seq in {2, 3}
        assert (binding.state is BindingState.CONSUMED) == (folder.binding_book.head_seq == 3)

    _crash_each_call(tmp_path, prepare, act, check)


def test_crashes_while_the_checkpoint_is_replaced(tmp_path: Path) -> None:
    """(G18: the witness mark's crashes are tested in its own folder, test_g18.)"""

    def prepare(folder: P1Folder) -> None:
        folder.checkpoint.save(b"old")

    def act(folder: P1Folder) -> None:
        folder.checkpoint.save(b"new")

    def check(folder: P1Folder, _: object) -> None:
        assert folder.checkpoint.load() in {b"old", b"new"}

    calls = _crash_each_call(tmp_path, prepare, act, check)
    assert calls.count("fsync_dir") == 1


def test_crashes_while_an_empty_folder_is_made(tmp_path: Path) -> None:
    count = _path(tmp_path, "count")
    ops = CrashOps(count)
    ops.arm()
    _open(count, ops=ops).close()
    calls = list(ops.calls)
    assert calls[-1] == "fsync_dir"
    assert "replace .folder.json.tmp folder.json" in calls
    for k in range(1, len(calls) + 1):
        for cut in (False, True):
            path = _path(tmp_path, f"k{k}-{int(cut)}")
            ops = CrashOps(path)
            ops.arm(stop_at=k)
            with pytest.raises(Crash):
                _open(path, ops=ops)
            if cut:
                ops.cut_power()
            # G18: empty only when no file landed (a temporary file is not one)
            landed = {n for n in os.listdir(path) if n != ".lock" and not n.endswith(".tmp")}
            with _open(path) as again:  # the lock was let go
                assert again.was_empty == (not landed)
                assert again.start.kind == ("RESTART" if landed else "FIRST")
                assert (path / FOLDER).exists()  # made to the end


def test_crashes_while_a_cut_off_line_is_dropped_or_a_mark_raised(tmp_path: Path) -> None:
    path = _ledger_folder(tmp_path, "source")
    good = (path / LEDGER).read_bytes()
    lines = _lines(path)
    with _open(path) as folder:
        entries = folder.ledger_store.read(1)
    for name, data, mark in (
        ("cut", good + b'{"seq":', None),
        ("raise", good, folder_mark(len(lines) - 1, entry_hash(entries[-2]))),
    ):
        count = _path(tmp_path, f"{name}-count")
        shutil.copytree(path, count, dirs_exist_ok=True)
        _write(count, LEDGER, data)
        if mark is not None:
            _write(count, LEDGER_HEAD, mark)
        ops = CrashOps(count)
        ops.arm()
        _open(count, ops=ops).close()
        calls = list(ops.calls)
        assert calls
        if name == "cut":  # the drop is made to last before anything else
            at = calls.index(f"truncate {LEDGER}")
            assert calls[at + 1] == f"fsync {LEDGER}"
        for k in range(1, len(calls) + 1):
            for cut in (False, True):
                target = _path(tmp_path, f"{name}-k{k}-{int(cut)}")
                shutil.copytree(path, target, dirs_exist_ok=True)
                _write(target, LEDGER, data)
                if mark is not None:
                    _write(target, LEDGER_HEAD, mark)
                ops = CrashOps(target)
                ops.arm(stop_at=k)
                with pytest.raises(Crash):
                    _open(target, ops=ops)
                if cut:
                    ops.cut_power()
                with _open(target) as again:
                    assert again.ledger_store.read(1) == entries


# ---------------------------------------------------------------- 6. EXT


def test_a_copy_of_every_file_is_handed_to_the_external_port(tmp_path: Path) -> None:
    path = _path(tmp_path)
    kept: list[FolderCopy] = []

    class External:
        def keep(self, folder_copy: FolderCopy) -> None:
            kept.append(folder_copy)

    with _open(path) as folder:
        _spend(_ledger(folder))
        folder.binding_book.register(_approval())
        handed = folder.copy_to(External())
    assert kept == [handed]
    assert handed.ledger_id == LEDGER_ID
    assert set(handed.files) == {
        FOLDER,
        LEDGER,
        LEDGER_HEAD,
        BINDINGS,
        BINDINGS_HEAD,
        USES_HEAD,  # G23 (no use yet: no uses.jsonl)
        CHECKPOINT,
    }
    for name, data in handed.files.items():
        assert (path / name).read_bytes() == data
    with pytest.raises(TypeError):
        handed.files[LEDGER] = b""  # type: ignore[index]


# ---------------------------------------------------------------- the chain


def _chain(tmp_path: Path) -> Chain:
    """A chain on P1's folder and the witness mark's own folder (G18)."""
    witness = _witness(_path(tmp_path, "witness"))
    return Chain(folder=_open(_path(tmp_path), witness), witness_folder=witness)


def test_the_chain_keeps_the_witness_mark_in_its_own_folder(tmp_path: Path) -> None:
    chain = _chain(tmp_path)
    try:
        assert chain.folder is not None
        assert chain.witness_folder is not None
        assert chain.entrance is not None
        chain.boot()
        mark = chain.witness_folder.mark()
        assert mark is not None
        assert chain.durable.mark is None
        assert not (chain.folder.path / WITNESS_HEAD).exists()
        seen = chain.seen_head()
        assert seen is not None
        assert (seen.seq, seen.record_hash) == (mark.seq, mark.record_hash)
        assert chain.folder.ledger_store.read(1)[0].body.kind == "FIRST_START"
    finally:
        chain.let_folders_go()


def test_a_whole_folder_put_back_from_an_older_copy_goes_through_the_restore_gate(
    tmp_path: Path,
) -> None:
    """Every file put back together from an older copy holds together on its own: the
    folder cannot tell it from the newest. The restore gate does, from the witness: the
    ledger is found behind the witnessed checkpoint and the month is raised to it, so
    the used amount does not go down."""
    chain = _chain(tmp_path)
    assert chain.folder is not None
    path = chain.folder.path
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    for n, actual in ((1, 20), (2, 30)):
        chain.start_run(f"plan-{n}", f"run-{n}")
        body = body_of(f"call {n}")
        result = chain.call(f"run-{n}", chain.owner_approves(body, max_cost=40), body=body)
        chain.answer(result, actual=actual)
        chain.finish_run(f"run-{n}")
        if n == 1:
            old = {p.name: p.read_bytes() for p in path.iterdir() if p.name != ".lock"}
            assert chain.state().month_usage(DEC) == 20
    used = chain.state().month_usage(DEC)
    assert used == 20 + 30
    assert chain.folder is not None
    chain.folder.close()
    for name in [p.name for p in path.iterdir() if p.name != ".lock"]:
        (path / name).unlink()
    for name, data in old.items():
        _write(path, name, data)

    decision, restarted = chain.restart_from_folder()

    assert restarted.folder is not None
    assert restarted.folder.start.kind == "RESTART"
    assert decision.open
    assert decision.ledger_rolled_back
    assert decision.usage_floor[DEC] == used
    assert restarted.state().month_usage(DEC) == used  # not the old copy's 20
    restarted.folder.close()
