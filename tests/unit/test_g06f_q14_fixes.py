"""pre-3a G06f: the fixes decided after the Q14 review (docs/reviews/G06F_Q14_FIXES.md).

1. A settled hold is not used again: ``hold_next_month`` that finds its hold settled
   refuses with ``HOLD_SETTLED`` (before it looks at the month stop), and
   ``MONTH_RESUME`` leaves a settled hold's ``unsent`` as it is. The caller takes a new
   hold with a new ``call_id``, judged on the month's stop and cap as they are now.
2. A checkpoint (P1's mark) that is not of its form is refused like one whose MAC does
   not verify (``CHECKPOINT_BROKEN``); the ledger does not read from the start.
3. The mark file is opened with ``O_NONBLOCK``: a FIFO in its place does not hang the load.
4. The folder holding the mark folder lets no group or other write in it unless it is
   sticky (``PARENT_NOT_PRIVATE``), and the mark file has one link (``LINKED``).
5. Each check of the mark file (owner, type, size before reading, the temporary file's
   ``O_EXCL | O_NOFOLLOW``) has a test of its own.

Fakes only (a fake store, files under pytest's own basetemp). Cost: $0.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import spend_checkpoint_file as scf
from agent_core.adapters.spend_checkpoint_file import CheckpointFileError, SpendCheckpointFile
from agent_core.spend.chain import entry_hash, month_resume_message
from agent_core.spend.checkpoint import read_checkpoint
from agent_core.spend.errors import (
    SpendHoldNotSendableError,
    SpendIntegrityError,
    SpendRefusedError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import HoldNextMonth, HoldSettle, MonthStop, SignedEntry
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

DEC = "2026-12"
JAN = "2027-01"
LEDGER_ID = "ledger-a"


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1")


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"o" * 32, key_id="owner-1")


class MemCheckpoint:
    """A ``SpendCheckpointStore`` in memory."""

    def __init__(self) -> None:
        self.data: bytes | None = None
        self.saves = 0

    def load(self) -> bytes | None:
        return self.data

    def save(self, data: bytes) -> None:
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


def _open(ledger: SpendLedger, month: str, *, amount: int = 10_000, cap: int = 10_000) -> None:
    ledger.open_envelope(envelope_id=f"env-a-{month}", env_id="env-a", month=month,
                         amount=amount, monthly_cap=cap)  # fmt: skip


def _alloc(ledger: SpendLedger, n: int, amount_max: int = 100) -> None:
    ledger.allocate(alloc_id=f"alloc-{n}", run_plan_id=f"plan-{n}", run_id=f"run-{n}",
                    env_id="env-a", month=DEC, amount_max=amount_max)  # fmt: skip


def _reads(store: FakeSpendStore) -> list[int]:
    return [n for op, n in store.calls if op == "read"]


def _refused(fn: Callable[[], object]) -> str:
    with pytest.raises(SpendRefusedError) as exc:
        fn()
    return exc.value.reason


# ================================================================== 1. a settled hold


def _stopped_jan(jan_cap: int = 300) -> tuple[SpendLedger, FakeSpendStore]:
    """December allocation ``alloc-1`` (500); January's cap ``jan_cap``."""
    ledger, store = _ledger()
    _open(ledger, DEC)
    _open(ledger, JAN, amount=jan_cap, cap=jan_cap)
    _alloc(ledger, 1, 500)
    return ledger, store


def _hold(ledger: SpendLedger, amount: int, call: str = "call-1") -> SignedEntry:
    return ledger.hold_next_month(hold_id=f"h-{call}", alloc_id="alloc-1", month=JAN,
                                  call_id=call, amount=amount)  # fmt: skip


def _not_sendable(ledger: SpendLedger, amount: int, call: str) -> None:
    with pytest.raises(SpendHoldNotSendableError) as exc:
        _hold(ledger, amount, call)
    assert exc.value.reason == "HOLD_MONTH_STOPPED"


def _resume(ledger: SpendLedger, store: FakeSpendStore) -> SignedEntry:
    stop = [e for e in store.entries if isinstance(e.body, MonthStop)][-1]
    assert isinstance(stop.body, MonthStop)
    sig = _owner().sign(month_resume_message(ledger_id=LEDGER_ID, month=stop.body.month,
                                             stop_no=stop.body.stop_no,
                                             stop_hash=entry_hash(stop)))  # fmt: skip
    return ledger.resume_month(month=stop.body.month, stop_no=stop.body.stop_no,
                               stop_hash=entry_hash(stop), owner_signature=sig)  # fmt: skip


def _holds(store: FakeSpendStore) -> int:
    return sum(isinstance(e.body, HoldNextMonth) for e in store.entries)


def test_q14_u1_a_settled_unsent_hold_asked_again_after_the_resume_is_refused() -> None:
    ledger, store = _stopped_jan()
    _not_sendable(ledger, 400, "call-1")  # January over its cap 300: stopped
    ledger.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1")
    _resume(ledger, store)
    assert not ledger.state().month_stopped(JAN)
    held = _holds(store)
    assert _refused(partial(_hold, ledger, 400, "call-1")) == "HOLD_SETTLED"
    assert _refused(partial(_hold, ledger, 400, "call-1")) == "HOLD_SETTLED"  # every time
    reason = _refused(partial(ledger.settle_hold, hold_id="h-call-1", settle_id="s-2", kept=400))
    assert reason == "HOLD_SETTLED"
    assert _holds(store) == held  # nothing written
    assert ledger.state().month_total(JAN) == 0


def test_q14_u2_a_settled_hold_asked_again_while_stopped_is_refused_as_settled() -> None:
    ledger, _ = _stopped_jan()
    _not_sendable(ledger, 400, "call-1")
    ledger.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1")
    assert ledger.state().month_stopped(JAN)
    assert _refused(partial(_hold, ledger, 400, "call-1")) == "HOLD_SETTLED"


def test_q14_u4_the_holds_settled_at_the_first_and_second_stop_are_refused() -> None:
    ledger, store = _stopped_jan()
    _not_sendable(ledger, 400, "call-1")  # the first stop
    ledger.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1")
    _resume(ledger, store)
    sent = _hold(ledger, 15, "call-2")  # answered: it may be sent
    _not_sendable(ledger, 295, "call-3")  # 15 + 295 > 300: the second stop
    ledger.settle_unsent_hold(hold_id="h-call-3", settle_id="s-3")
    _resume(ledger, store)
    stops = [e.body for e in store.entries if isinstance(e.body, MonthStop)]
    assert [s.stop_no for s in stops] == [1, 2]
    assert _refused(partial(_hold, ledger, 295, "call-3")) == "HOLD_SETTLED"
    assert _refused(partial(_hold, ledger, 400, "call-1")) == "HOLD_SETTLED"
    assert _hold(ledger, 15, "call-2") == sent  # the hold not settled is answered as before
    assert ledger.state().month_total(JAN) == 15


def test_q14_u5_with_two_handles_the_hold_one_settled_is_refused_to_the_other() -> None:
    a, store = _stopped_jan()
    b, _ = _ledger(store)
    _not_sendable(b, 400, "call-1")  # B asks and is stopped
    a.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1")  # A reconciles
    _resume(a, store)
    assert _refused(partial(_hold, b, 400, "call-1")) == "HOLD_SETTLED"  # B asks again
    assert b.state().month_total(JAN) == 0


def test_a_new_call_id_takes_a_new_hold_judged_on_the_month_as_it_is_now() -> None:
    ledger, store = _stopped_jan()
    _not_sendable(ledger, 400, "call-1")
    ledger.settle_unsent_hold(hold_id="h-call-1", settle_id="s-1")
    _resume(ledger, store)
    entry = _hold(ledger, 100, "call-1b")
    assert entry == store.entries[-1]
    assert ledger.state().month_total(JAN) == 100
    _not_sendable(ledger, 250, "call-1c")  # 100 + 250 > 300: stops January again
    assert ledger.state().month_stopped(JAN)


def test_the_resume_leaves_a_settled_hold_unsent_and_lifts_the_others() -> None:
    ledger, store = _stopped_jan()
    _not_sendable(ledger, 400, "call-a")
    _not_sendable(ledger, 10, "call-b")
    ledger.settle_unsent_hold(hold_id="h-call-a", settle_id="s-a")
    _resume(ledger, store)
    state = ledger.state()
    a, b = state.hold("h-call-a"), state.hold("h-call-b")
    assert a is not None
    assert b is not None
    assert (a.settled, a.unsent) == (True, True)
    assert (b.settled, b.unsent) == (False, False)


def test_a_hold_settled_with_something_kept_is_refused_when_asked_again() -> None:
    ledger, _ = _stopped_jan()
    _hold(ledger, 100, "call-1")
    ledger.settle_hold(hold_id="h-call-1", settle_id="s-1", kept=80)
    assert _refused(partial(_hold, ledger, 100, "call-1")) == "HOLD_SETTLED"
    assert ledger.state().month_total(JAN) == 80


def test_a_hold_not_settled_is_answered_as_before() -> None:
    ledger, store = _stopped_jan()
    _not_sendable(ledger, 400, "call-1")
    _not_sendable(ledger, 400, "call-1")  # asked again while stopped: still not sendable
    entry = store.entries[-2]
    assert isinstance(entry.body, HoldNextMonth)
    ledger.settle_hold(hold_id="h-call-1", settle_id="s-1", kept=200)
    assert ledger.state().month_total(JAN) == 200
    assert not any(isinstance(e.body, HoldSettle) and e.body.kept == 0 for e in store.entries)


# ================================================================== 2. a broken mark


def _checkpointed() -> tuple[SpendLedger, FakeSpendStore, MemCheckpoint]:
    cp = MemCheckpoint()
    ledger, store = _ledger(checkpoint=cp)
    _open(ledger, DEC)
    _alloc(ledger, 1)
    _alloc(ledger, 2)
    ledger.state()
    return ledger, store, cp


def _good_doc(cp: MemCheckpoint) -> dict[str, Any]:
    assert cp.data is not None
    doc: dict[str, Any] = json.loads(cp.data)
    return doc


BROKEN = {
    "empty": b"",
    "text": b"not json",
    "bytes": b"\xff\xfe",
    "list": b"[]",
    "no-body": b'{"v":1}',
    "version": b'{"v":2,"body":{},"mac":{}}',
    "constant": b'{"v":NaN,"body":{},"mac":{}}',
    "duplicate-key": b'{"v":1,"v":1,"body":{},"mac":{}}',
}


@pytest.mark.parametrize("data", list(BROKEN.values()), ids=list(BROKEN))
def test_a_broken_mark_is_refused_and_nothing_is_read(data: bytes) -> None:
    _, store, cp = _checkpointed()
    cp.data = data
    store.calls.clear()
    restarted, _ = _ledger(store, cp)
    with pytest.raises(SpendIntegrityError) as exc:
        restarted.state()
    assert (exc.value.reason, exc.value.seq) == ("CHECKPOINT_BROKEN", 0)
    assert _reads(store) == []
    assert cp.data == data  # left for the owner


@pytest.mark.parametrize(
    "edit",
    ["mac-key-id-int", "mac-not-hex", "mac-missing", "mac-extra-field", "body-list", "v-text",
     "extra-field"],
)  # fmt: skip
def test_a_mark_of_another_form_is_refused_as_broken(edit: str) -> None:
    _, store, cp = _checkpointed()
    doc = _good_doc(cp)
    if edit == "mac-key-id-int":
        doc["mac"]["key_id"] = 1
    elif edit == "mac-not-hex":
        doc["mac"]["value"] = "xyz"
    elif edit == "mac-missing":
        del doc["mac"]
    elif edit == "mac-extra-field":
        doc["mac"]["note"] = "x"
    elif edit == "body-list":
        doc["body"] = []
    elif edit == "v-text":
        doc["v"] = "1"
    else:
        doc["note"] = "x"
    cp.data = json.dumps(doc).encode()
    restarted, _ = _ledger(store, cp)
    with pytest.raises(SpendIntegrityError) as exc:
        restarted.state()
    assert exc.value.reason == "CHECKPOINT_BROKEN"
    with pytest.raises(SpendIntegrityError) as direct:
        read_checkpoint(cp.data, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)
    assert direct.value.reason == "CHECKPOINT_BROKEN"


def test_q14_m3_a_broken_mark_over_a_cut_ledger_does_not_hide_the_cut() -> None:
    ledger, store, cp = _checkpointed()
    _alloc(ledger, 3)
    _alloc(ledger, 4)
    ledger.state()
    assert _good_doc(cp)["body"]["head_seq"] == 5
    del store.entries[3:]  # P3 rolled back to 3 records
    cp.data = b'{"v":1,"body":{},"mac":{"key_id":1}}'  # and the mark is broken
    restarted, _ = _ledger(store, cp)
    with pytest.raises(SpendIntegrityError) as exc:
        restarted.state()
    assert exc.value.reason == "CHECKPOINT_BROKEN"
    good, _ = _ledger(store, MemCheckpoint())  # once the owner removes the mark
    assert good.state().head_seq == 3


def test_with_the_mark_removed_the_ledger_reads_from_the_start() -> None:
    _, store, cp = _checkpointed()
    cp.data = None
    store.calls.clear()
    restarted, _ = _ledger(store, cp)
    assert restarted.state().head_seq == 3
    assert _reads(store) == [1]
    assert cp.data is not None  # saved again


# ================================================================== 3-5. the mark file


def _private_dir(tmp_path: Path, name: str = "p1") -> Path:
    d = tmp_path / name
    d.mkdir(mode=0o700)
    os.chmod(d, 0o700)
    return d


def _reason(fn: Callable[[], object]) -> str:
    with pytest.raises(CheckpointFileError) as exc:
        fn()
    return exc.value.reason


class _Os:
    """The adapter's ``os``: the real one, but for the names given."""

    def __init__(self, **names: object) -> None:
        self._names = names

    def __getattr__(self, name: str) -> object:
        if name in self._names:
            return self._names[name]
        return getattr(os, name)


def _other_uid(info: os.stat_result) -> os.stat_result:
    fields = list(info[:10])
    fields[4] = info.st_uid + 1  # st_uid
    return os.stat_result(fields)


def test_a_fifo_in_the_marks_place_is_refused_at_once(tmp_path: Path) -> None:
    path = _private_dir(tmp_path) / "mark.json"
    os.mkfifo(path, 0o600)
    f = SpendCheckpointFile(path)
    box: dict[str, object] = {}

    def load() -> None:
        try:
            box["result"] = f.load()
        except CheckpointFileError as exc:
            box["result"] = exc.reason

    worker = threading.Thread(target=load, daemon=True)
    worker.start()
    worker.join(2.0)
    if worker.is_alive():
        try:  # let the waiting open go, so the test does not hang
            fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        worker.join(5.0)
        pytest.fail("the load waited for a writer")
    assert box["result"] == "NOT_A_FILE"


def test_a_folder_in_the_marks_place_is_not_a_file(tmp_path: Path) -> None:
    path = _private_dir(tmp_path) / "mark.json"
    path.mkdir(mode=0o700)
    assert _reason(SpendCheckpointFile(path).load) == "NOT_A_FILE"


def test_a_regular_file_still_reads_back_whole(tmp_path: Path) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json")
    data = bytes(range(256)) * 9000  # over one read of 1 MiB
    f.save(data)
    assert f.load() == data


@pytest.mark.parametrize("mode", [0o777, 0o770, 0o757, 0o775, 0o720])
def test_a_parent_others_may_write_in_is_refused(tmp_path: Path, mode: int) -> None:
    parent = tmp_path / "parent"
    parent.mkdir()
    f = SpendCheckpointFile(_private_dir(parent) / "mark.json")
    f.save(b"one")
    os.chmod(parent, mode)
    assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"
    os.chmod(parent, 0o700)
    assert f.load() == b"one"


@pytest.mark.parametrize("mode", [0o1777, 0o1770, 0o755, 0o700, 0o555])
def test_a_sticky_or_closed_parent_is_taken(tmp_path: Path, mode: int) -> None:
    parent = tmp_path / "parent"
    parent.mkdir()
    f = SpendCheckpointFile(_private_dir(parent) / "mark.json")
    f.save(b"one")
    os.chmod(parent, mode)
    try:
        assert f.load() == b"one"
        f.save(b"two")  # written in the mark folder, which stays 0700
        assert f.load() == b"two"
    finally:
        os.chmod(parent, 0o700)


def test_a_mark_file_with_a_second_link_is_refused(tmp_path: Path) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json")
    f.save(b"one")
    os.link(f.path, tmp_path / "copy.json")
    assert _reason(f.load) == "LINKED"
    os.unlink(tmp_path / "copy.json")
    assert f.load() == b"one"


def test_a_mark_file_of_another_owner_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json")
    f.save(b"one")

    def fstat(fd: int) -> os.stat_result:  # G06g: the folder is checked by fstat too
        info = os.fstat(fd)
        return _other_uid(info) if stat.S_ISREG(info.st_mode) else info

    monkeypatch.setattr(scf, "os", _Os(fstat=fstat))
    assert _reason(f.load) == "NOT_PRIVATE"


def test_a_mark_folder_of_another_owner_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = _private_dir(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")

    def fstat(fd: int) -> os.stat_result:  # G06g: the folder opened is checked by fstat
        info = os.fstat(fd)
        same = (info.st_dev, info.st_ino) == (os.stat(d).st_dev, os.stat(d).st_ino)
        return _other_uid(info) if same else info

    monkeypatch.setattr(scf, "os", _Os(fstat=fstat))
    assert _reason(f.load) == "DIR_NOT_PRIVATE"
    assert _reason(partial(f.save, b"two")) == "DIR_NOT_PRIVATE"


def test_a_file_in_the_folders_place_is_refused(tmp_path: Path) -> None:
    d = tmp_path / "p1"
    d.write_bytes(b"")
    os.chmod(d, 0o600)
    f = SpendCheckpointFile(d / "mark.json")
    assert _reason(f.load) == "DIR_UNAVAILABLE"
    assert _reason(partial(f.save, b"one")) == "DIR_UNAVAILABLE"


def test_a_mark_file_above_the_limit_is_refused_before_any_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = SpendCheckpointFile(_private_dir(tmp_path) / "mark.json", max_bytes=8)
    f.save(b"12345678")
    f.path.write_bytes(b"123456789")
    reads: list[int] = []

    def read(fd: int, n: int) -> bytes:
        reads.append(n)
        return os.read(fd, n)

    monkeypatch.setattr(scf, "os", _Os(read=read))
    assert _reason(f.load) == "TOO_LARGE"
    assert reads == []


def test_a_symlink_put_in_the_temporary_files_place_is_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = _private_dir(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")
    temporary = d / "mark.json.tmp"
    temporary.write_bytes(b"left")

    def unlink(path: object) -> None:
        os.unlink(path)  # type: ignore[arg-type]
        os.symlink(outside, temporary)  # put in the moment the left file is gone

    monkeypatch.setattr(scf, "os", _Os(unlink=unlink))
    assert _reason(partial(f.save, b"two")) == "WRITE_FAILED"
    monkeypatch.undo()
    assert outside.read_bytes() == b"outside"
    assert f.load() == b"one"
