"""G19: the fixes of P137 (docs/reviews/G17_P1_FOLDER.md chapter 16).

1. Low 1: a ``close`` that fails after a line (or a mark) was written is a write whose
   outcome is unknown: the folder stops, and with it the ledger and the send entrance;
   not one byte leaves after it.
2. Low 2: the stop is the folder's (the store's), not one handle's: every handle made
   from the same folder, now or later, refuses ``ALLOCATE``, ``CALL_HOLD`` and
   ``HOLD_NEXT_MONTH``. Only a new process that goes the way of a restart (the folder
   opened again) is not stopped.
3. Point 5: one holder at a time is a lock on the folder itself (its ``O_DIRECTORY``
   descriptor), not on a ``.lock`` file anyone of the same UID can remove.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import agent_core
from agent_core.adapters.p1_folder import P1Folder, P1FolderError, WitnessFolder
from agent_core.spend.errors import SpendRefusedError, SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from pre3a_support.chain import DEC, ENV, LEDGER_ID, Chain, body_of, owner_signer, p1_signer
from pre3a_support.crash_ops import CrashOps
from pre3a_support.spend_fakes import FakeSpendStore


def _path(base: Path, name: str) -> Path:
    path = base / name
    path.mkdir(parents=True)
    path.chmod(0o700)
    return path


def _chain(base: Path) -> tuple[Chain, CrashOps, CrashOps]:
    p1_ops, w_ops = CrashOps(base / "p1"), CrashOps(base / "w")
    witness = WitnessFolder(_path(base, "w"), ledger_id=LEDGER_ID, ops=w_ops)
    folder = P1Folder(_path(base, "p1"), ledger_id=LEDGER_ID, witness=witness, ops=p1_ops)
    chain = Chain(folder=folder, witness_folder=witness)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    return chain, p1_ops, w_ops


def _bytes(chain: Chain) -> int:
    return sum(len(c.received) for c in chain.p3.transport.connections)


def _spending(ledger: SpendLedger, alloc_id: str) -> dict[str, Callable[[], object]]:
    return {
        "ALLOCATE": lambda: ledger.allocate(
            alloc_id="alloc-x",
            run_plan_id="plan-3",
            run_id="run-x",
            env_id=ENV,
            month=DEC,
            amount_max=10,
        ),
        "CALL_HOLD": lambda: ledger.hold_call(
            alloc_id=alloc_id, hold_id="h-x", month=DEC, amount=5
        ),
        "HOLD_NEXT_MONTH": lambda: ledger.hold_next_month(
            hold_id="hn-x", alloc_id=alloc_id, month="2027-01", call_id="call-x", amount=5
        ),
    }


def _refused(ledger: SpendLedger, alloc_id: str) -> dict[str, str]:
    """How each kind of new spending ends on ``ledger``."""
    got = {}
    for kind, spend in _spending(ledger, alloc_id).items():
        try:
            spend()
            got[kind] = "WRITTEN"
        except SpendRefusedError as exc:
            got[kind] = exc.reason
    return got


STOPPED_ALL = dict.fromkeys(("ALLOCATE", "CALL_HOLD", "HOLD_NEXT_MONTH"), "SPENDING_STOPPED")


# ---------------------------------------------------------------- 1. a close that fails


@pytest.mark.parametrize(
    ("ops_of", "label"),
    [
        ("p1", "close bindings.jsonl"),  # P137: the consume of run 1
        ("p1", "close ledger.jsonl"),  # the RELEASE of run 1
        ("p1", "close .ledger.head.tmp"),  # the ledger's head mark
        ("p1", "close .bindings.head.tmp"),  # the book's head mark
        ("w", "close .witness_head.json.tmp"),  # P1's mark of the witness head
    ],
)
def test_a_close_that_fails_stops_everything_and_nothing_leaves(
    tmp_path: Path, ops_of: str, label: str
) -> None:
    """P137's scene: run 1 finishes and the close of a file it wrote fails; a call of
    run 2 (another Run, bound before) must not leave the host."""
    chain, p1_ops, w_ops = _chain(tmp_path)
    chain.start_run("plan-1", "run-1")
    chain.start_run("plan-2", "run-2")
    body = body_of("run 1")
    first = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert first.sent
    chain.answer(first, actual=25)
    ops = p1_ops if ops_of == "p1" else w_ops
    ops.arm(fail_on=label)
    with pytest.raises(Exception):  # noqa: B017,PT011 - how it ends depends on the file
        chain.finish_run("run-1")
    assert ops.fail_on is None  # the close was reached and failed
    ops.arm()
    assert chain.folder is not None
    assert chain.witness_folder is not None
    stopped = chain.folder if ops_of == "p1" else chain.witness_folder
    assert stopped.stopped is not None  # the folder whose close failed
    assert chain.ledger.spending_stopped is not None
    assert chain.entrance is not None
    assert chain.entrance.stopped is not None
    before = _bytes(chain)
    body = body_of("run 2 after the failure")
    second = chain.call("run-2", chain.owner_approves(body, max_cost=10), body=body)
    assert (second.sent, second.stage) == (False, "STOPPED")
    assert _bytes(chain) == before
    chain.let_folders_go()


@pytest.mark.parametrize(
    ("label", "error", "reason"),
    [
        # the book: a line that may have been written
        ("close bindings.jsonl", P1FolderError, "WRITE_OUTCOME_UNKNOWN"),
        # the ledger: not "nothing written"; it looks again and the stopped folder answers
        # nothing
        ("close ledger.jsonl", SpendStoreError, "UNAVAILABLE"),
    ],
)
def test_a_close_that_fails_is_an_unknown_outcome(
    tmp_path: Path, label: str, error: type[Exception], reason: str
) -> None:
    """The line went to the file before the close failed: the folder does not take it in
    memory; it is read back only when the folder is opened again."""
    chain, p1_ops, _ = _chain(tmp_path)
    chain.start_run("plan-1", "run-1")
    p1_ops.arm(fail_on=label)
    with pytest.raises(error) as failed:
        chain.finish_run("run-1")
    assert getattr(failed.value, "reason", None) == reason
    p1_ops.arm()
    assert chain.folder is not None
    assert chain.folder.stopped is not None
    with pytest.raises(SpendStoreError):
        chain.state()
    _, restarted = chain.restart_from_folder()
    assert restarted.folder is not None
    assert restarted.folder.stopped is None
    assert restarted.ledger.spending_stopped is None
    restarted.let_folders_go()


# ---------------------------------------------------------------- 2. the folder's stop


def _other(chain: Chain, start: LedgerStart) -> SpendLedger:
    assert chain.folder is not None
    return SpendLedger(
        store=chain.folder.ledger_store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=start,
        checkpoint=chain.folder.checkpoint,
    )


def test_a_stop_holds_for_every_handle_of_the_folder(tmp_path: Path) -> None:
    """P137 E1c: the witness mark not written (P1's folder itself fine) stopped one
    handle; another handle on the same folder -- of the same start, or of a start made
    afterwards -- gave new spending. Now it refuses, until the folder is opened again."""
    chain, _, w_ops = _chain(tmp_path)
    chain.start_run("plan-1", "run-1")
    body = body_of("x")
    result = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert result.sent
    w_ops.arm(fail_on="replace .witness_head.json.tmp witness_head.json")
    with pytest.raises(P1FolderError, match="WRITE_FAILED"):
        chain.answer(result, actual=25)
    w_ops.arm()
    assert chain.folder is not None
    assert chain.folder.stopped is None  # P1's folder wrote nothing wrong
    assert chain.folder.spending_stopped == "MARK_NOT_WRITTEN"
    count = len(chain.folder.ledger_store.read(1))
    same_start = _other(chain, chain.ledger.start)
    assert same_start.spending_stopped == "MARK_NOT_WRITTEN"
    assert _refused(same_start, "alloc-run-1") == STOPPED_ALL
    later = _other(chain, LedgerStart.restart())  # a start made after the stop
    assert later.spending_stopped == "MARK_NOT_WRITTEN"
    assert _refused(later, "alloc-run-1") == STOPPED_ALL
    assert len(chain.folder.ledger_store.read(1)) == count  # nothing written
    # a new process: the folders let go and opened again (the way of a restart)
    _, restarted = chain.restart_from_folder()
    assert restarted.folder is not None
    assert restarted.folder.spending_stopped is None
    assert restarted.ledger.spending_stopped is None
    restarted.let_folders_go()


def test_a_stop_of_the_folder_is_every_handles_stop(tmp_path: Path) -> None:
    """P1's folder stopped (a hold not written): a handle made afterwards on its store
    says so and refuses, before it reads anything."""
    chain, p1_ops, _ = _chain(tmp_path)
    chain.start_run("plan-1", "run-1")
    p1_ops.arm(fail_on="fsync ledger.jsonl")
    body = body_of("x")
    with pytest.raises(SpendStoreError):
        chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    p1_ops.arm()
    assert chain.folder is not None
    assert chain.folder.stopped is not None
    later = _other(chain, LedgerStart.restart())
    assert later.spending_stopped == chain.folder.stopped
    assert _refused(later, "alloc-run-1") == STOPPED_ALL
    chain.let_folders_go()


def test_a_stop_of_a_store_without_a_folder_holds_for_its_start() -> None:
    """A store that keeps no stop of its own (the fakes, P3's store): the handles of the
    same start share the stop; the next start reads the ledger back and is not stopped."""
    store = FakeSpendStore()
    start = LedgerStart.first()

    def handle(of: LedgerStart) -> SpendLedger:
        return SpendLedger(
            store=store,
            signer=p1_signer(),
            owner_verifier=owner_signer(),
            ledger_id=LEDGER_ID,
            start=of,
        )

    one = handle(start)
    one.record_first_start()
    one.open_envelope(envelope_id="envl-1", env_id=ENV, month=DEC, amount=500, monthly_cap=500)
    one.allocate(
        alloc_id="alloc-1", run_plan_id="plan-1", run_id="run-1", env_id=ENV, month=DEC,
        amount_max=100,
    )  # fmt: skip
    store.append_faults.append("fail")
    with pytest.raises(SpendStoreError):
        one.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=5)
    two = handle(start)
    assert two.spending_stopped == "WRITE_FAILED"
    assert _refused(two, "alloc-1") == STOPPED_ALL
    assert handle(LedgerStart.restart()).spending_stopped is None


def _stop_of(folder: P1Folder) -> str | None:
    return folder.spending_stopped


def test_stop_spending_on_the_folder_keeps_the_first_reason(tmp_path: Path) -> None:
    witness = WitnessFolder(_path(tmp_path, "w"), ledger_id=LEDGER_ID)
    with P1Folder(_path(tmp_path, "p1"), ledger_id=LEDGER_ID, witness=witness) as folder:
        assert _stop_of(folder) is None
        with pytest.raises(ValueError, match="reason"):
            folder.stop_spending("")
        folder.stop_spending("MARK_NOT_WRITTEN")
        folder.stop_spending("OTHER")
        assert _stop_of(folder) == "MARK_NOT_WRITTEN"
        assert folder.stopped is None  # its files still answer: records of what happened
        assert folder.ledger_store.read(1) == ()
    witness.close()


# ---------------------------------------------------------------- 3. one holder


class _NoMark:
    def mark(self) -> None:
        return None

    def raise_mark(self, mark: object) -> None:
        raise AssertionError("not used")


_CHILD = """
import sys
from pathlib import Path
from agent_core.adapters.p1_folder import P1Folder, P1FolderError, WitnessFolder
kind, path = sys.argv[1], Path(sys.argv[2])
class _NoMark:
    def mark(self): return None
    def raise_mark(self, mark): raise AssertionError
try:
    if kind == "p1":
        P1Folder(path, ledger_id=sys.argv[3], witness=_NoMark()).close()
    else:
        WitnessFolder(path, ledger_id=sys.argv[3]).close()
    print("OPENED")
except P1FolderError as exc:
    print(exc.reason)
"""


def _held(kind: str, path: Path) -> Any:
    if kind == "p1":
        return P1Folder(path, ledger_id=LEDGER_ID, witness=_NoMark())
    return WitnessFolder(path, ledger_id=LEDGER_ID)


def _open_in_another_process(kind: str, path: Path) -> str:
    src = str(Path(agent_core.__file__).resolve().parents[1])
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONPATH": src}
    done = subprocess.run(  # this interpreter, a fixed script
        [sys.executable, "-c", _CHILD, kind, str(path), LEDGER_ID],
        cwd=path.parent,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.mark.parametrize("kind", ["p1", "w"])
def test_removing_a_lock_file_lets_no_second_holder_in(tmp_path: Path, kind: str) -> None:
    path = _path(tmp_path, kind)
    held = _held(kind, path)
    try:
        (path / ".lock").unlink(missing_ok=True)  # anyone of the same UID could
        assert not (path / ".lock").exists()
        assert _open_in_another_process(kind, path) == "FOLDER_IN_USE"
    finally:
        held.close()
    assert _open_in_another_process(kind, path) == "OPENED"  # let go: the next one opens


@pytest.mark.parametrize("kind", ["p1", "w"])
def test_the_folder_keeps_no_lock_file(tmp_path: Path, kind: str) -> None:
    """The lock is on the folder itself: no ``.lock`` is made, and one left behind is
    a name the folder does not hold (``UNKNOWN_ENTRY``)."""
    path = _path(tmp_path, kind)
    opened = _held(kind, path)
    opened.close()
    assert ".lock" not in os.listdir(path)
    (path / ".lock").write_bytes(b"")
    (path / ".lock").chmod(0o600)
    with pytest.raises(P1FolderError, match="UNKNOWN_ENTRY"):
        _held(kind, path)
