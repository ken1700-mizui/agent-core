"""G23: P139's points (claude/p139-evidence d879cf1).

1. (P139 point 1) P1 raised its mark of the witness head, then could not add the record
   to the witness: the record waits in P1's mark folder, with the mark, and is added again
   at the next write or at the next start, only when the witness head is one below the
   mark and the waiting record is exactly the one the mark names (its bytes, its hash, its
   seq, its link to the witness head). Then a restart opens and the owner can resume.
   Any other disagreement stops as before. P139's five scenes: the floor, the checkpoint
   after it, a Run's start, a Run's end, the checkpoint after a CHARGE.
2. (P139 point 2, #20) ExactApproval uses are kept in P1's folder and counted after a
   restart: a used approval is refused as used even if the epoch binding (G13 #6) were
   not there (P139's mutant M2).
3. (G13 #9) After the SpendApproval expired, a Run started before it makes no new call;
   what already happened (CHARGE, RELEASE, OUTCOME_UNKNOWN) is still recorded.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.p1_folder import WITNESS_HEAD, P1Folder, P1FolderError, WitnessFolder
from agent_core.ports.witness import WitnessUnreachableError, witness_hash
from agent_core.safety.revocation import RevocationCause
from agent_core.spend.approval import RunPlan, SpendApproval
from agent_core.spend.errors import SpendRefusedError, SpendStoreError
from agent_core.types.ids import ApprovalId
from agent_core.types.safety import ApproverRole, ExactApproval
from pre3a_support.chain import (
    CONFIG_HASH,
    DEC,
    DEST,
    ENV,
    LEDGER_ID,
    SITE,
    ApprovedCall,
    Chain,
    body_of,
)

SCOPE = f"egress:{DEST}"


def _private(base: Path, name: str) -> Path:
    path = base / name
    path.mkdir(parents=True)
    path.chmod(0o700)
    return path


def _on_folders(base: Path) -> Chain:
    witness = WitnessFolder(_private(base, "w"), ledger_id=LEDGER_ID)
    folder = P1Folder(_private(base, "p1"), ledger_id=LEDGER_ID, witness=witness)
    chain = Chain(folder=folder, witness_folder=witness)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=1000)
    chain.start_run("plan-1", "run-1")
    chain.start_run("plan-2", "run-2")
    return chain


def _sends(chain: Chain) -> int:
    """Requests that reached P3: the connections that carried any bytes."""
    return sum(1 for c in chain.p3.transport.connections if c.received)


def _approve(chain: Chain, cost: int) -> tuple[ApprovedCall, bytes]:
    body = body_of(f"g23 call {chain._bump()}")
    return chain.owner_approves(body, max_cost=cost), body


def _attempt(call: Callable[[], object]) -> str:
    try:
        call()
    except BaseException as exc:  # noqa: BLE001 - the answer is what is looked at
        return f"refused {getattr(exc, 'reason', None) or type(exc).__name__}"
    return "taken"


def _fail_once(chain: Chain, nth: int = 1) -> None:
    """The witness cannot take its ``nth`` next record (once); later ones it takes."""
    witness = chain.witness
    real = witness.append
    count = {"n": 0}

    def append(record: Any) -> bool:
        count["n"] += 1
        if count["n"] == nth:
            raise WitnessUnreachableError("down")
        return real(record)

    witness.append = append  # type: ignore[method-assign]


def _floor(chain: Chain) -> object:
    return chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)


def _charge(chain: Chain) -> object:
    approved, body = _approve(chain, 5)
    res = chain.call("run-1", approved, body=body)
    assert res.stage == "SENT"
    _fail_once(chain)
    chain.answer(res, actual=3)
    return None


SCENES: dict[str, tuple[int, Callable[[Chain], object]]] = {
    "floor (R2)": (1, _floor),
    "checkpoint after the floor (R5)": (2, _floor),
    "a Run's start (SPEND_ALLOCATION)": (1, lambda c: c.start_run("plan-3", "run-3")),
    "a Run's end (SPEND_RELEASE)": (1, lambda c: c.finish_run("run-2")),
}


def _break(chain: Chain, scene: str) -> None:
    if scene == "the checkpoint after a CHARGE":
        _attempt(lambda: _charge(chain))
        return
    nth, act = SCENES[scene]
    _fail_once(chain, nth)
    _attempt(lambda: act(chain))


ALL_SCENES = [*SCENES, "the checkpoint after a CHARGE"]


def _mark_ahead(chain: Chain) -> None:
    """P1 is stopped and its mark is one above the witness head (P139's state)."""
    assert chain.folder is not None
    assert chain.folder.spending_stopped is not None
    mark = chain.seen_head()
    assert mark is not None
    assert mark.seq == chain.witness.head_seq + 1


def _added_once(chain: Chain, mark: Any) -> None:
    """The mark's record is in the witness at the mark's seq, once (the restart writes
    its own records after it), and nothing waits any more."""
    records = chain.witness.records
    assert witness_hash(records[mark.seq - 1]) == mark.record_hash
    assert sum(witness_hash(r) == mark.record_hash for r in records) == 1
    assert chain.witness_folder is not None
    assert chain.witness_folder.pending() is None


def _resumes_and_sends_once(restarted: Chain) -> None:
    restarted.owner_resumes_after_restore()
    restarted.owner_opens_envelope("envl-9", amount=100, monthly_cap=1000)
    restarted.owner_spend_approval(("plan-9", 50), approval_id="appr-9")
    restarted.start_run("plan-9", "run-9", approval_id="appr-9")
    before = _sends(restarted)
    approved, body = _approve(restarted, 10)
    assert restarted.call("run-9", approved, body=body).stage == "SENT"
    again = restarted.call("run-9", approved, body=body)
    assert (again.stage, again.reason) == ("APPROVAL", "USED")
    assert _sends(restarted) - before == 1


# ---------------------------------------------------------------- 1. added again


@pytest.mark.parametrize("scene", ALL_SCENES)
def test_t01_a_record_the_witness_missed_once_is_added_again_at_the_start(
    tmp_path: Path, scene: str
) -> None:
    chain = _on_folders(tmp_path)
    _break(chain, scene)
    _mark_ahead(chain)
    mark = chain.seen_head()
    assert mark is not None
    decision, restarted = chain.restart_from_folder()
    assert (decision.open, tuple(decision.blocked)) == (True, ())
    _added_once(restarted, mark)
    _resumes_and_sends_once(restarted)
    restarted.let_folders_go()


def test_t02_the_next_write_adds_it_again_and_the_running_stop_stays(tmp_path: Path) -> None:
    chain = _on_folders(tmp_path)
    _break(chain, "a Run's start (SPEND_ALLOCATION)")
    _mark_ahead(chain)
    mark = chain.seen_head()
    assert mark is not None
    assert chain.witness_folder is not None
    assert chain.witness_folder.pending() is not None  # it waits with the mark
    chain.witness_checkpoint()  # the next write
    assert chain.witness.head_seq == mark.seq + 1
    assert chain.witness_folder.pending() is None  # the checkpoint was added: none waits
    assert witness_hash(chain.witness.records[mark.seq - 1]) == mark.record_hash
    # the running P1 stays stopped (G18): only a restart and the owner open it
    approved, body = _approve(chain, 5)
    res = chain.call("run-1", approved, body=body)
    assert res.stage == "STOPPED"
    decision, restarted = chain.restart_from_folder()
    assert decision.open
    _resumes_and_sends_once(restarted)
    restarted.let_folders_go()


@pytest.mark.parametrize("fault", ["unreachable", "lost_reply"])
def test_t03_a_crash_while_adding_it_again(tmp_path: Path, fault: str) -> None:
    chain = _on_folders(tmp_path)
    _break(chain, "floor (R2)")
    _mark_ahead(chain)
    mark = chain.seen_head()
    assert mark is not None
    chain.witness.append_faults.append(fault)  # type: ignore[arg-type]  # the start's add fails, or its answer is lost
    with pytest.raises(WitnessUnreachableError):
        chain.restart_from_folder()
    expected = mark.seq - 1 if fault == "unreachable" else mark.seq
    assert chain.witness.head_seq == expected
    # the next start: added now, or found added already (nothing added twice)
    decision, restarted = chain.restart_from_folder()
    assert decision.open
    _added_once(restarted, mark)
    _resumes_and_sends_once(restarted)
    restarted.let_folders_go()


@pytest.mark.parametrize(
    "change",
    [
        "the record's body",
        "the record's seq",
        "the record's signature",
        "an extra field",
        "the bytes only (spaces)",
    ],
)
def test_t04_a_changed_waiting_record_is_not_added(tmp_path: Path, change: str) -> None:
    chain = _on_folders(tmp_path)
    _break(chain, "a Run's end (SPEND_RELEASE)")
    _mark_ahead(chain)
    assert chain.witness_folder is not None
    witness_path = chain.witness_folder.path
    head = chain.witness.head_seq
    chain.let_folders_go()
    path = witness_path / WITNESS_HEAD
    document = json.loads(path.read_bytes())
    key = next(k for k in document if k not in {"v", "kind", "ledger_id", "seq", "record_hash"})
    record = document[key]
    if change == "the record's body":
        record["body"]["amount_used"] += 1
    elif change == "the record's seq":
        record["seq"] += 1
    elif change == "the record's signature":
        record["signature"]["value"] = "0" * 64
    elif change == "an extra field":
        record["extra"] = 1
    if change == "the bytes only (spaces)":
        path.write_bytes(json.dumps(document, sort_keys=True).encode())
    else:
        path.write_bytes(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())
    with pytest.raises(P1FolderError) as exc:  # P1's mark folder refuses to open
        _restart_on(chain, tmp_path)
    assert exc.value.reason == "WITNESS_MARK_BROKEN"
    assert chain.witness.head_seq == head  # nothing added


def _restart_on(chain: Chain, base: Path) -> tuple[Any, Chain]:
    """Open the folders again after they were let go (as ``restart_from_folder``)."""
    chain.witness_folder = WitnessFolder(base / "w", ledger_id=LEDGER_ID)
    chain.folder = P1Folder(base / "p1", ledger_id=LEDGER_ID, witness=chain.witness_folder)
    return chain.restart_from_folder()


def test_t05_any_other_disagreement_still_stops(tmp_path: Path) -> None:
    # the witness lost one more record than the waiting one: two below the mark
    chain = _on_folders(tmp_path / "a")
    _break(chain, "a Run's start (SPEND_ALLOCATION)")
    _mark_ahead(chain)
    chain.witness.records.pop()
    head = chain.witness.head_seq
    decision, restarted = chain.restart_from_folder()
    assert not decision.open
    assert "WITNESS_ROLLED_BACK" in decision.blocked
    assert restarted.witness.head_seq == head
    restarted.let_folders_go()
    # the witness holds another record at the mark's seq: forked
    chain = _on_folders(tmp_path / "b")
    _break(chain, "a Run's start (SPEND_ALLOCATION)")
    mark = chain.seen_head()
    assert mark is not None
    other = chain.witness.seal(chain.witness.records[-1].body)
    chain.witness.records.append(other)
    decision, restarted = chain.restart_from_folder()
    assert not decision.open
    assert restarted.witness.head_seq == mark.seq
    assert witness_hash(restarted.witness.records[-1]) != mark.record_hash
    assert restarted.witness_folder is not None
    assert restarted.witness_folder.pending() is not None  # still waits: not the same record
    restarted.let_folders_go()


def test_t06_in_memory_the_next_write_adds_it_again() -> None:
    chain = Chain()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=1000)
    _fail_once(chain)
    assert _attempt(lambda: chain.start_run("plan-1", "run-1")).startswith("refused")
    mark = chain.seen_head()
    assert mark is not None
    assert mark.seq == chain.witness.head_seq + 1
    chain.witness_checkpoint()
    assert witness_hash(chain.witness.records[mark.seq - 1]) == mark.record_hash
    assert chain.witness.head_seq == mark.seq + 1


# ---------------------------------------------------------------- 2. uses kept


def test_t07_an_approvals_use_is_kept_in_p1s_folder(tmp_path: Path) -> None:
    witness = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    folder = P1Folder(_private(tmp_path, "p1"), ledger_id=LEDGER_ID, witness=witness)
    uses = folder.approval_uses
    assert uses.claim("appr-x-1", 1)
    assert not uses.claim("appr-x-1", 1)
    uses.revoke("appr-x-2")
    folder.close()
    witness.close()
    witness = WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)
    folder = P1Folder(tmp_path / "p1", ledger_id=LEDGER_ID, witness=witness)
    again = folder.approval_uses
    assert again.uses("appr-x-1") == 1
    assert not again.claim("appr-x-1", 1)
    assert again.revoked("appr-x-2")
    assert again.claim("appr-x-3", 2)
    assert again.snapshot() == {"appr-x-1": 1, "appr-x-3": 1}
    folder.close()
    witness.close()


def _same_id_again(chain: Chain, first: ApprovedCall, body: bytes) -> ApprovedCall:
    """The owner signs, for the same request, an approval with the id of ``first``
    bound to the current epoch: only the kept use can refuse it (P139's M2)."""
    old = first.signed.approval
    now_ms = int(chain.wall.now().timestamp() * 1000)
    approval = ExactApproval(
        approval_version=1,
        approval_id=ApprovalId(str(old.approval_id)),
        tenant_id=old.tenant_id,
        action_hash=chain.approved_action(first.destination_id, first.request_hash, first.max_cost),
        approver_id=old.approver_id,
        approver_role=ApproverRole.OWNER,
        granted_at_ms=now_ms,
        expires_at_ms=now_ms + 600_000,
        max_uses=1,
    )
    assert body
    return ApprovedCall(
        signed=chain.owner_channel.approve(approval),
        destination_id=first.destination_id,
        request_hash=first.request_hash,
        max_cost=first.max_cost,
    )


def test_t08_a_used_approval_stays_used_after_a_restart(tmp_path: Path) -> None:
    chain = _on_folders(tmp_path)
    approved, body = _approve(chain, 25)
    assert chain.call("run-1", approved, body=body).stage == "SENT"  # no answer (C4)
    assert _sends(chain) > 0
    decision, restarted = chain.restart_from_folder()
    assert decision.open
    sent = _sends(restarted)  # the new P1's PEP and P3 (nothing sent there yet)
    restarted.owner_resumes_after_restore()
    restarted.owner_opens_envelope("envl-9", amount=100, monthly_cap=1000)
    restarted.owner_spend_approval(("plan-9", 50), approval_id="appr-9")
    restarted.start_run("plan-9", "run-9", approval_id="appr-9")
    again = _same_id_again(restarted, approved, body)
    res = restarted.call("run-9", again, body=body)
    assert (res.stage, res.reason) == ("APPROVAL", "USED")
    assert _sends(restarted) == sent  # the same request is not sent a second time
    # a new approval (a new id) still goes once
    fresh, fresh_body = _approve(restarted, 10)
    assert restarted.call("run-9", fresh, body=fresh_body).stage == "SENT"
    assert _sends(restarted) > sent
    restarted.let_folders_go()


# ---------------------------------------------------------------- 3. expired


def _short_approval(chain: Chain) -> SpendApproval:
    now = chain.wall.now()
    plans = tuple(
        RunPlan(
            run_plan_id=f"plan-{n}",
            task_id=f"task-plan-{n}",
            config_id="cfg-1",
            config_hash=CONFIG_HASH,
            model_id="model-a",
            estimate=50,
            max_cost=50,
        )
        for n in ("s", "t", "u")
    )
    return SpendApproval(
        approval_id="appr-s",
        approver="owner",
        approval_epoch=chain.approval_epoch,
        valid_from=now - timedelta(hours=1),
        expires_at=now + timedelta(minutes=30),
        monthly_cap=1000,
        model_ids=("model-a",),
        environment_id=ENV,
        site_id=SITE,
        run_plans=plans,
    )


def test_t09_after_the_spend_approval_expired_a_started_run_makes_no_new_call() -> None:
    chain = Chain()
    chain.boot()
    short = _short_approval(chain)
    chain.book.register(short)
    chain.approvals["appr-s"] = short
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-s", "run-s", approval_id="appr-s")
    chain.start_run("plan-u", "run-u", approval_id="appr-s")
    approved, body = _approve(chain, 10)
    sent = chain.call("run-s", approved, body=body)  # while it is valid
    assert sent.stage == "SENT"
    lost_approved, lost_body = _approve(chain, 10)
    lost = chain.call("run-u", lost_approved, body=lost_body)
    assert lost.stage == "SENT"
    chain.wall.t = chain.wall.now() + timedelta(hours=1)  # expired, the same month
    before = _sends(chain)
    late, late_body = _approve(chain, 10)
    res = chain.call("run-s", late, body=late_body)
    assert (res.stage, res.reason) == ("BINDING", "EXPIRED")
    assert _sends(chain) == before
    # what already happened is recorded
    chain.answer(sent, actual=4)  # CHARGE
    chain.answer_lost(lost)  # OUTCOME_UNKNOWN
    chain.finish_run("run-s")  # RELEASE
    state = chain.state()
    alloc = state.allocation("alloc-run-s")
    assert alloc is not None
    assert alloc.actual_confirmed == 4  # the CHARGE
    assert alloc.released  # the RELEASE
    unknown = state.allocation("alloc-run-u")
    assert unknown is not None
    assert unknown.pending_unknown == 10  # OUTCOME_UNKNOWN: its largest cost stays counted
    assert state.month_usage(DEC) >= 4 + 10
    assert _attempt(lambda: chain.start_run("plan-t", "run-t", approval_id="appr-s")).startswith(
        "refused"
    )


def test_t10_the_books_call_check_takes_the_time() -> None:
    chain = Chain()
    chain.boot()
    short = _short_approval(chain)
    chain.book.register(short)
    chain.approvals["appr-s"] = short
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-s", "run-s", approval_id="appr-s")
    epoch = chain.approval_epoch
    now = chain.wall.now()
    assert chain.book.check_call("run-s", current_epoch=epoch, now=now).run_id == "run-s"
    with pytest.raises(SpendRefusedError, match="EXPIRED"):
        chain.book.check_call("run-s", current_epoch=epoch, now=now + timedelta(hours=1))


# ---------------------------------------------------------------- edges


def test_t11_a_waiting_record_not_linked_to_the_witness_head_is_not_added(
    tmp_path: Path,
) -> None:
    """The witness head is one below the mark, but it is another record than the one
    the waiting record follows: nothing is added and the restart stops as before."""
    chain = _on_folders(tmp_path)
    _break(chain, "a Run's start (SPEND_ALLOCATION)")
    _mark_ahead(chain)
    last = chain.witness.records[-1]
    chain.witness.records[-1] = chain.witness.seal(
        chain.witness.records[0].body, seq=last.seq, prev_hash=last.prev_hash
    )
    head = chain.witness.head_seq
    decision, restarted = chain.restart_from_folder()
    assert not decision.open
    assert restarted.witness.head_seq == head
    restarted.let_folders_go()


def test_t12_the_mark_folder_keeps_the_waiting_record_with_the_mark(tmp_path: Path) -> None:
    from agent_core.adapters.p1_folder import HeadMark
    from agent_core.ports.witness import CostCheckpointBody, EnvelopeMark
    from agent_core.runtime.send_entrance import MemoryHeadMarks
    from pre3a_support.witness_fakes import FakeWitness

    fake = FakeWitness()
    body = CostCheckpointBody(
        kind="COST_CHECKPOINT",
        ledger_seq=1,
        ledger_hash="sha256:" + "1" * 64,
        months=(),
    )
    first = fake.seal(body)
    second = fake.seal(body, seq=2, prev_hash=witness_hash(first))
    folder = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    memory = MemoryHeadMarks()
    for marks in (folder, memory):
        mark1 = HeadMark(seq=1, record_hash=witness_hash(first))
        mark2 = HeadMark(seq=2, record_hash=witness_hash(second))
        with pytest.raises((P1FolderError, ValueError)):
            marks.hold(mark1, second)  # type: ignore[arg-type]  # not the mark's record
        assert marks.mark() is None
        marks.hold(mark1, first)  # type: ignore[arg-type]
        assert marks.pending() == first
        marks.settle(mark2)  # type: ignore[arg-type]  # another mark: nothing
        assert marks.pending() == first
        marks.raise_mark(mark2)  # type: ignore[arg-type]  # raised past it: no longer waits
        assert marks.pending() is None
        marks.hold(mark2, second)  # type: ignore[arg-type]  # the same mark: now it waits
        assert marks.pending() == second
        marks.settle(mark2)  # type: ignore[arg-type]
        assert marks.pending() is None
        assert marks.mark() is not None
        assert (marks.mark().seq, marks.mark().record_hash) == (2, mark2.record_hash)  # type: ignore[union-attr]
    # a record too big for the mark file is not written (it could not be read back)
    big = CostCheckpointBody(
        kind="COST_CHECKPOINT",
        ledger_seq=1,
        ledger_hash="sha256:" + "1" * 64,
        months=(),
        envelopes=tuple(
            EnvelopeMark(envelope_id=f"envl-{n:05d}", state="OPEN") for n in range(3000)
        ),
    )
    third = fake.seal(big, seq=3, prev_hash=witness_hash(second))
    with pytest.raises(P1FolderError, match="MARK_TOO_BIG"):
        folder.hold(HeadMark(seq=3, record_hash=witness_hash(third)), third)
    assert folder.mark() == HeadMark(seq=2, record_hash=witness_hash(second))
    folder.close()


def test_t13_the_kept_uses_refuse_a_broken_chain(tmp_path: Path) -> None:
    from agent_core.adapters.p1_folder import USES

    witness = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    folder = P1Folder(_private(tmp_path, "p1"), ledger_id=LEDGER_ID, witness=witness)
    assert folder.approval_uses.claim("appr-x-1", 2)
    assert folder.approval_uses.claim("appr-x-1", 2)
    folder.close()
    witness.close()
    path = tmp_path / "p1" / USES
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(lines[1] + lines[0])  # the two uses swapped
    witness = WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)
    with pytest.raises(P1FolderError, match="CHAIN_BROKEN"):
        P1Folder(tmp_path / "p1", ledger_id=LEDGER_ID, witness=witness)
    witness.close()


def test_t14_a_use_not_written_counts_nothing_and_stops(tmp_path: Path) -> None:
    from pre3a_support.crash_ops import CrashOps

    ops = CrashOps(tmp_path / "p1")
    witness = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    tmp_path.joinpath("p1").mkdir()
    tmp_path.joinpath("p1").chmod(0o700)
    folder = P1Folder(tmp_path / "p1", ledger_id=LEDGER_ID, witness=witness, ops=ops)
    chain = Chain(folder=folder, witness_folder=witness)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=1000)
    chain.start_run("plan-1", "run-1")
    approved, body = _approve(chain, 10)
    ops.arm(fail_on="open uses.jsonl")
    before = _sends(chain)
    # the use is not written, the folder stops (G18); the hold cannot be given back in
    # the stopped folder either, so the call raises
    with pytest.raises(SpendStoreError, match="UNAVAILABLE"):
        chain.call("run-1", approved, body=body)
    ops.arm()
    assert _sends(chain) == before  # nothing sent
    assert chain.entrance is not None
    # G19: the first failure is the one kept (the open of uses.jsonl); the folder answers
    # nothing more (G18)
    assert (chain.entrance.stopped, folder.stopped) == ("OPEN_FAILED", "OPEN_FAILED")
    chain.let_folders_go()
    # S3 (P140 note 3): the use was held with its mark in the witness folder before its
    # line failed: after a restart it is appended again and counts (the approval is
    # "used"; nothing was sent with it)
    witness = WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)
    reopened = P1Folder(tmp_path / "p1", ledger_id=LEDGER_ID, witness=witness)
    assert reopened.approval_uses.uses(str(approved.signed.approval.approval_id)) == 1
    assert _sends(chain) == before
    reopened.close()
    witness.close()


def _waiting_in_memory() -> Chain:
    """An in-memory P1 whose record waits with its mark (the witness missed it once)."""
    chain = Chain()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=1000)
    _fail_once(chain)
    assert _attempt(lambda: chain.start_run("plan-1", "run-1")).startswith("refused")
    assert chain.durable.marks.pending() is not None
    return chain


def test_t15_an_added_record_no_longer_waits() -> None:
    chain = _waiting_in_memory()
    mark = chain.seen_head()
    added = chain.witness_writer.add_waiting()
    assert added is not None
    assert witness_hash(added) == mark.record_hash  # type: ignore[union-attr]
    assert chain.durable.marks.pending() is None  # settled at once, not at the next write
    assert chain.witness_writer.add_waiting() is None  # nothing waits: nothing added
    assert chain.witness.head_seq == mark.seq  # type: ignore[union-attr]


def test_t16_a_failed_add_stops_the_ledger_it_was_asked_for() -> None:
    """A P1 that comes back (from its backup, in memory) with the record still waiting:
    the witness is down, the add fails, and that P1's spending is stopped."""
    chain = _waiting_in_memory()
    backup = chain.backup()
    restored = Chain(
        durable=chain.durable,
        entries=backup.entries,
        generations=backup.generations,
        wall=chain.wall,
        with_pep=False,
        restored=True,
    )
    assert restored.ledger.spending_stopped is None
    restored.witness.append_faults.append("unreachable")
    with pytest.raises(WitnessUnreachableError):
        restored.witness_writer.add_waiting()
    assert restored.ledger.spending_stopped == "WAITING_NOT_ADDED"


def test_t17_a_waiting_record_that_is_not_the_marks_is_not_added() -> None:
    """Marks that hand over a record of the mark's seq whose hash is not the mark's (a
    broken marks store): nothing is added."""
    chain = _waiting_in_memory()
    waiting = chain.durable.marks.pending()
    assert waiting is not None
    other = chain.witness.seal(
        chain.witness.records[0].body, seq=waiting.seq, prev_hash=waiting.prev_hash
    )
    chain.durable.marks._marks._pending = other  # the broken store
    head = chain.witness.head_seq
    assert chain.witness_writer.add_waiting() is None
    assert chain.witness.head_seq == head


def test_t18_a_kept_record_missing_a_field_of_its_form_is_refused(tmp_path: Path) -> None:
    """The kept record must be the record's own form to the byte: a field left out that
    reads back as its default (``envelopes: null``) is a change too."""
    from agent_core.adapters.p1_folder import HeadMark
    from agent_core.ports.witness import CostCheckpointBody
    from pre3a_support.witness_fakes import FakeWitness

    fake = FakeWitness()
    record = fake.seal(
        CostCheckpointBody(
            kind="COST_CHECKPOINT", ledger_seq=1, ledger_hash="sha256:" + "1" * 64, months=()
        )
    )
    folder = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    folder.hold(HeadMark(seq=1, record_hash=witness_hash(record)), record)
    folder.close()
    path = tmp_path / "w" / WITNESS_HEAD
    document = json.loads(path.read_bytes())
    assert document["pending"]["body"]["envelopes"] is None
    del document["pending"]["body"]["envelopes"]
    path.write_bytes(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())
    with pytest.raises(P1FolderError, match="WITNESS_MARK_BROKEN"):
        WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)


def test_t19_a_kept_use_must_follow_the_one_before(tmp_path: Path) -> None:
    """A use line rewritten with another ``prev`` (and its head rewritten to match, as
    one who can write the folder could) is refused: the lines are a chain."""
    from agent_core.adapters import p1_folder
    from agent_core.adapters.p1_folder import USES, USES_HEAD

    witness = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    folder = P1Folder(_private(tmp_path, "p1"), ledger_id=LEDGER_ID, witness=witness)
    assert folder.approval_uses.claim("appr-x-1", 2)
    assert folder.approval_uses.claim("appr-x-1", 2)
    folder.close()
    witness.close()
    uses = tmp_path / "p1" / USES
    lines = uses.read_bytes().splitlines()
    second = json.loads(lines[1])
    second["prev"] = "sha256:" + "0" * 64
    lines[1] = p1_folder.canonical(second)
    uses.write_bytes(b"".join(line + b"\n" for line in lines))
    head = tmp_path / "p1" / USES_HEAD
    mark = json.loads(head.read_bytes())
    mark["hash"] = p1_folder._uses_hash(lines[1])
    head.write_bytes(p1_folder.canonical(mark))
    witness = WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)
    with pytest.raises(P1FolderError, match="CHAIN_BROKEN"):
        P1Folder(tmp_path / "p1", ledger_id=LEDGER_ID, witness=witness)
    witness.close()
