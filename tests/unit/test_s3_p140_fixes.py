"""S3: the fixes of P140's findings (low 1-3, notes 1-3, the mutant H12).

1. An entrance answer that cannot say nothing was sent (a write that failed after bytes
   left: stage ``GATE``, the attempt not ``nothing_sent``) is kept as ``UNKNOWN`` and
   counts toward the day's limit.
2. A stop holds in memory first, finishes the Runs it covers, then writes its record; a
   record that cannot be written leaves the stop held (until a restart).
3. The heads of the SNS folder's chains (posts, book) and of P1's ``uses`` chain are
   marked in another folder (as G18's witness mark): an old copy, or lines dropped with
   their head rewritten, are refused; a record held with its mark and not yet in its
   chain is appended again on opening (as G23).
4. The book's owner key is not the ledger owner's: the same key id or the same bytes are
   refused when the book is made.
5. The checker refuses text with direction controls; the screen marks other invisible
   characters (the hash stays that of the text).
6. A form from another Origin is refused (P140's mutant H12).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import p1_folder as pf
from agent_core.adapters.p1_folder import P1Folder, P1FolderError, WitnessFolder
from agent_core.runtime.send_entrance import SendEntrance
from agent_core.spend.chain import GENESIS_HASH
from agent_core_harness.accounts import ALL, AccountBook, book_message, resume_document
from agent_core_harness.posts import Draft
from agent_core_harness.store import FileOps, SnsFolder, line_hash
from pre3a_support.chain import LEDGER_ID, ApprovedCall, Chain, body_of, owner_signer
from sns_support.device import HmacVerifier
from sns_support.world import BOOK_ID, posts_on, world

LABEL = "[AI-assisted post]"
TEXTS = (
    "Morning light on the counter while the kettle warms up slowly.",
    "A quiet street market where every stall smells of citrus.",
    "Three small habits that keep a busy week calm and steady.",
    "The old bridge at dusk, painted orange by the last sun.",
    "Notes from a rainy afternoon spent reading by the window.",
)
BIDI = (*range(0x202A, 0x202F), *range(0x2066, 0x206A))
INVISIBLE = (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD, 0xE0041)


def _reason(call: Callable[[], object]) -> str:
    try:
        got = call()
    except Exception as exc:  # noqa: BLE001 - the reason is what the test reads
        return str(getattr(exc, "reason", None) or type(exc).__name__)
    stage = getattr(got, "stage", None)
    return "taken" if stage is None else f"outcome {stage}"


def _draft(account_id: str = "acct-a", n: int = 0, *, text: str | None = None) -> Draft:
    images = ("img://1",) if account_id == "acct-b" else ()
    body = text if text is not None else f"{TEXTS[n]}\n{LABEL}"
    return Draft(account_id=account_id, text=body, image_refs=images)


def _folder(base: Path) -> Path:
    path = base / "sns"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir(mode=0o700)
    return path


def _sns(w: Any) -> SnsFolder:
    assert w.folder is not None
    folder: SnsFolder = w.folder
    return folder


def _entrance(w: Any) -> SendEntrance:
    assert w.chain.entrance is not None
    entrance: SendEntrance = w.chain.entrance
    return entrance


def _files(path: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()}


def _put(path: Path, files: dict[str, bytes]) -> None:
    for p in list(path.iterdir()):
        if p.is_file():
            p.unlink()
    for name, data in files.items():
        (path / name).write_bytes(data)
        (path / name).chmod(0o600)


class _Port:
    """A PEP port: ``during`` runs while the post waits at the PEP's check."""

    def __init__(self, w: Any, during: Callable[[], None]) -> None:
        self.p3, self.during, self.sends = w.chain.p3, during, 0

    @property
    def pep_instance_id(self) -> Any:
        return self.p3.pep_instance_id

    def check(self, sealed: object, **kw: Any) -> Any:
        answer = self.p3.check(sealed, **kw)
        self.during()
        return answer

    def grant_lease(self, ttl: float) -> None:
        self.p3.entrance.grant_lease(ttl)

    def send(self, *args: Any, **kw: Any) -> Any:
        self.sends += 1
        return self.p3.entrance.send(*args, **kw)

    def revoke(self, new_gen: int) -> Any:
        return self.p3.revoke(new_gen)


# ---------------------------------------------------------------- 1. low 1


def test_l1_a_send_that_may_have_left_counts() -> None:
    """P140 B04: the PEP's write fails after bytes left; the entrance answers ``GATE``."""
    w = world()
    w.set_limit("acct-a", 1)
    w.chain.p3.transport.write_scripts.append([20, "fail_after_send"])
    out = w.publish(w.approve(_draft(n=0)))
    assert out.stage == "GATE"
    assert out.attempt is not None
    assert not out.attempt.nothing_sent
    assert [r.stage for r in w.log.records()] == ["UNKNOWN"]
    assert w.log.count("acct-a", w.today()) == 1
    assert _reason(lambda: w.publish(w.approve(_draft(n=1)))) == "DAILY_LIMIT"


def test_l1_a_send_that_left_nothing_does_not_count() -> None:
    """Control: the PEP's write fails before any byte left (``nothing_sent``)."""
    w = world()
    w.set_limit("acct-a", 1)
    w.chain.p3.transport.write_scripts.append(["fail"])
    out = w.publish(w.approve(_draft(n=0)))
    assert out.attempt is not None
    assert out.attempt.nothing_sent
    assert [r.stage for r in w.log.records()] == [out.stage]
    assert out.stage not in ("SENT", "STARTED", "UNKNOWN")
    assert w.log.count("acct-a", w.today()) == 0
    assert w.publish(w.approve(_draft(n=1))).stage == "SENT"


# ---------------------------------------------------------------- 2. low 2


class _FailStop(FileOps):
    armed = False

    def write(self, fd: int, data: bytes) -> int:
        if self.armed and b'"STOP"' in data:
            raise OSError(28, "no space left")
        return super().write(fd, data)


def test_l2_a_stop_whose_record_cannot_be_written_still_stops(tmp_path: Path) -> None:
    """P140 S06: the owner's stop while a post waits at the PEP's check; the STOP record
    cannot be written (the disk is full)."""
    ops = _FailStop()
    w = world(folder=_folder(tmp_path), ops=ops)
    ready = w.approve(_draft("acct-a"))
    tried: list[str] = []

    def press() -> None:
        ops.armed = True
        tried.append(_reason(lambda: w.stop("acct-a", "owner pressed stop")))

    port = _Port(w, press)
    _entrance(w).use_pep(port)
    _reason(lambda: w.publish(ready))
    assert tried in (["STORE_WRITE_FAILED"], ["STORE_OUTCOME_UNKNOWN"])
    assert port.sends == 0
    assert posts_on(w.chain, "threads-a") == []
    assert "run-post-a" not in _entrance(w).open_runs
    assert w.book.stopped("acct-a") == "owner pressed stop"  # held in memory
    assert w.stops.stopped("acct-a") is not None
    assert w.book.stopped("acct-b") is None
    # its line was held with its mark before the write failed: a restart appends it
    w2 = w.reopen(ops=FileOps())
    assert w2.book.stopped("acct-a") == "owner pressed stop"


def test_l2_a_stop_whose_mark_cannot_be_written_holds_until_a_restart(tmp_path: Path) -> None:
    """The marks folder's write fails: nothing of the record is kept anywhere; the stop
    holds in memory, the Run is finished, and a restart starts without it."""

    class _FailMarks(FileOps):
        armed = False

        def write(self, fd: int, data: bytes) -> int:
            if self.armed and data.startswith(b'{"book_id"') and b"sns-marks" in data:
                raise OSError(28, "no space left")
            return super().write(fd, data)

    ops = _FailMarks()
    w = world(folder=_folder(tmp_path), ops=ops)
    ops.armed = True
    assert _reason(lambda: w.stop("acct-a", "owner pressed stop")) == "STORE_WRITE_FAILED"
    assert w.book.stopped("acct-a") == "owner pressed stop"
    assert "run-post-a" not in _entrance(w).open_runs
    assert _reason(lambda: w.publish(w.approve(_draft("acct-a")))) in (
        "STORE_STOPPED",
        "ACCOUNT_STOPPED",
    )
    w2 = w.reopen(ops=FileOps())
    assert w2.book.stopped("acct-a") is None


def test_l2_the_record_is_written_after_the_runs_are_finished(tmp_path: Path) -> None:
    seen: list[bool] = []
    holder: list[Any] = []

    class _Watch(FileOps):
        def write(self, fd: int, data: bytes) -> int:
            if b'"STOP"' in data and holder:
                seen.append("run-post-a" in holder[0].chain.entrance.open_runs)
            return super().write(fd, data)

    w = world(folder=_folder(tmp_path), ops=_Watch())
    holder.append(w)
    w.stop("acct-a", "owner pressed stop")
    assert seen
    assert not any(seen)
    assert w.reopen().book.stopped("acct-a") == "owner pressed stop"


def test_l2_the_record_is_kept_when_finishing_a_run_fails(tmp_path: Path) -> None:
    from agent_core.runtime.send_entrance import EntranceRefusedError

    class _Fails:
        def finish_run(self, run_id: str) -> None:
            raise EntranceRefusedError("BROKEN")

    w = world(folder=_folder(tmp_path))
    w.stops._closer = _Fails()
    assert _reason(lambda: w.stop("acct-a", "owner pressed stop")) == "BROKEN"
    assert w.book.stopped("acct-a") == "owner pressed stop"
    assert w.reopen().book.stopped("acct-a") == "owner pressed stop"


def test_l2_a_held_stop_is_not_taken_twice_or_resumed(tmp_path: Path) -> None:
    ops = _FailStop()
    w = world(folder=_folder(tmp_path), ops=ops)
    ops.armed = True
    tried = _reason(lambda: w.stop(ALL, "owner pressed stop"))
    assert tried in ("STORE_WRITE_FAILED", "STORE_OUTCOME_UNKNOWN")
    assert w.book.stopped() == "owner pressed stop"
    assert w.book.stopped("acct-b") == "owner pressed stop"
    assert _reason(lambda: w.approve(_draft("acct-b"))) in ("STORE_STOPPED", "SNS_STOPPED")
    assert _reason(lambda: w.resume(ALL)) == "STORE_STOPPED"
    assert w.book.stopped() == "owner pressed stop"


def test_l2_a_held_stop_in_memory_book() -> None:
    """The book in memory: the stop holds before its record is kept (``hold`` first)."""
    w = world()
    order: list[str] = []
    real = w.book._journal.append

    def append(record: dict[str, Any]) -> None:
        order.append(f"kept {record['kind']} stopped={w.book.stopped('acct-a') is not None}")
        real(record)

    w.book._journal.append = append  # type: ignore[method-assign]
    w.stop("acct-a", "x")
    assert order == ["kept STOP stopped=True"]
    assert w.book.stopped("acct-a") == "x"
    w.resume("acct-a")
    assert w.book.stopped("acct-a") is None


# ---------------------------------------------------------------- 3. low 3, note 3


def test_l3_an_old_copy_of_the_folder_is_refused(tmp_path: Path) -> None:
    """P140 F01: the count would go back from 2 to 1 and acct-b's stop would be gone."""
    w = world(folder=_folder(tmp_path))
    path = _sns(w).path
    w.set_limit("acct-a", 2)
    assert w.publish(w.approve(_draft(n=0))).stage == "SENT"
    copy = _files(path)
    assert w.publish(w.approve(_draft(n=1))).stage == "SENT"
    w.stop("acct-b", "owner paused b")
    _sns(w).close()
    _put(path, copy)
    assert _reason(w.reopen) == "ROLLED_BACK"


def test_l3_lines_dropped_with_their_head_rewritten_are_refused(tmp_path: Path) -> None:
    """P140 F02: posts.jsonl emptied, posts.head rewritten for an empty chain."""
    w = world(folder=_folder(tmp_path))
    path = _sns(w).path
    w.set_limit("acct-a", 1)
    assert w.publish(w.approve(_draft(n=0))).stage == "SENT"
    _sns(w).close()
    lines = (path / "posts.jsonl").read_bytes().splitlines()
    (path / "posts.jsonl").write_bytes(b"")
    head = (path / "posts.head").read_bytes()
    head = head.replace(b'"seq":2', b'"seq":0')
    head = head.replace(line_hash(lines[-1]).encode(), b"sha256:" + b"0" * 64)
    (path / "posts.head").write_bytes(head)
    assert _reason(w.reopen) == "ROLLED_BACK"


def test_l3_the_book_from_before_a_stop_is_refused(tmp_path: Path) -> None:
    """P140 F05: book.jsonl and book.head from before the STOP."""
    w = world(folder=_folder(tmp_path))
    path = _sns(w).path
    copy = _files(path)
    w.stop(ALL, "owner")
    _sns(w).close()
    _put(path, {**_files(path), "book.jsonl": copy["book.jsonl"], "book.head": copy["book.head"]})
    assert _reason(w.reopen) == "ROLLED_BACK"


def test_l3_a_missing_mark_is_refused(tmp_path: Path) -> None:
    w = world(folder=_folder(tmp_path))
    marks = _sns(w).marks.path
    assert w.publish(w.approve(_draft(n=0))).stage == "SENT"
    _sns(w).close()
    for p in marks.iterdir():
        p.unlink()
    assert _reason(w.reopen) == "MARK_MISSING"


def test_l3_a_folder_made_anew_under_old_marks_is_refused(tmp_path: Path) -> None:
    w = world(folder=_folder(tmp_path))
    path = _sns(w).path
    assert w.publish(w.approve(_draft(n=0))).stage == "SENT"
    _sns(w).close()
    _put(path, {})
    assert _reason(w.reopen) == "ROLLED_BACK"


def test_l3_unchanged_folder_opens_and_keeps_its_marks(tmp_path: Path) -> None:
    w = world(folder=_folder(tmp_path))
    w.set_limit("acct-a", 1)
    assert w.publish(w.approve(_draft(n=0))).stage == "SENT"
    w2 = w.reopen()
    assert w2.log.count("acct-a", w2.today()) == 1
    assert _reason(lambda: w2.publish(w2.approve(_draft(n=1)))) == "DAILY_LIMIT"
    w3 = w2.reopen()
    assert w3.book.limit("acct-a") == 1


class _FailLine(FileOps):
    """The chain's line is not written (its mark was held first): a crash between."""

    def __init__(self, word: bytes) -> None:
        self.word = word

    def write(self, fd: int, data: bytes) -> int:
        if data.startswith(b'{"prev"') and self.word in data:
            raise OSError(5, "io error")
        return super().write(fd, data)


def test_l3_a_held_record_is_appended_again(tmp_path: Path) -> None:
    """As G23: the STARTED record held with its mark, its line not written; on opening it
    is appended (and counts)."""
    w = world(folder=_folder(tmp_path), ops=_FailLine(b'"STARTED"'))
    w.set_limit("acct-a", 1)
    assert _reason(lambda: w.publish(w.approve(_draft(n=0)))).startswith("STORE_")
    assert posts_on(w.chain, "threads-a") == []
    w2 = w.reopen(ops=FileOps())
    assert [r.stage for r in w2.log.records()] == ["STARTED"]
    assert w2.log.count("acct-a", w2.today()) == 1
    assert _reason(lambda: w2.publish(w2.approve(_draft(n=1)))) == "DAILY_LIMIT"
    w3 = w2.reopen()  # settled: opens as it is
    assert [r.stage for r in w3.log.records()] == ["STARTED"]


def test_l3_a_held_record_that_does_not_follow_the_chain_is_refused(tmp_path: Path) -> None:
    w = world(folder=_folder(tmp_path), ops=_FailLine(b'"STARTED"'))
    path = _sns(w).path
    _reason(lambda: w.publish(w.approve(_draft(n=0))))
    _sns(w).close()
    head = json.loads((path / "posts.head").read_bytes())
    marks_file = next(_sns(w).marks.path.iterdir())
    document = json.loads(marks_file.read_bytes())
    held = document["chains"]["posts"]
    assert held["seq"] == head["seq"] + 1
    assert "line" in held
    held["line"] = held["line"].replace("STARTED", "STARTEX")
    marks_file.write_bytes(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())
    assert _reason(lambda: w.reopen(ops=FileOps())) == "MARK_MISMATCH"


# P1's uses chain (note 3)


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
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=200, monthly_cap=1000)
    chain.start_run("plan-1", "run-1")
    return chain


def _reopen(chain: Chain, base: Path) -> tuple[Any, Chain]:
    chain.witness_folder = WitnessFolder(base / "w", ledger_id=LEDGER_ID)
    chain.folder = P1Folder(base / "p1", ledger_id=LEDGER_ID, witness=chain.witness_folder)
    return chain.restart_from_folder()


def _approve(chain: Chain) -> tuple[ApprovedCall, bytes]:
    body = body_of(f"s3 call {chain._bump()}")
    return chain.owner_approves(body, max_cost=25), body


def test_n3_a_use_dropped_with_its_head_rewritten_is_refused(tmp_path: Path) -> None:
    """P140 G2c: the use dropped and uses.head rewritten opened with 0 uses."""
    chain = _on_folders(tmp_path)
    approved, body = _approve(chain)
    assert chain.call("run-1", approved, body=body).stage == "SENT"
    chain.let_folders_go()
    p1 = tmp_path / "p1"
    lines = (p1 / pf.USES).read_bytes().splitlines(keepends=True)
    (p1 / pf.USES).write_bytes(b"".join(lines[:-1]))
    last = pf._uses_hash(lines[-2].rstrip(b"\n")) if len(lines) > 1 else GENESIS_HASH
    head = json.loads((p1 / pf.USES_HEAD).read_bytes())
    head.update(seq=len(lines) - 1, hash=last)
    (p1 / pf.USES_HEAD).write_bytes(pf.canonical(head))
    with pytest.raises(P1FolderError) as raised:
        _reopen(chain, tmp_path)
    assert raised.value.reason == "ROLLED_BACK"


def test_n3_the_whole_folder_from_an_older_copy_goes_to_the_restore_gate(tmp_path: Path) -> None:
    """The ledger is older too (G17/G18): the folder opens, the gate finds the ledger
    behind the witness and stops P1; the uses mark follows the folder."""
    chain = _on_folders(tmp_path)
    p1 = tmp_path / "p1"
    approved, body = _approve(chain)
    assert chain.call("run-1", approved, body=body).stage == "SENT"
    old = {p.name: p.read_bytes() for p in p1.iterdir() if p.is_file()}
    chain.start_run("plan-2", "run-2")
    approved2, body2 = _approve(chain)
    assert chain.call("run-2", approved2, body=body2).stage == "SENT"
    chain.let_folders_go()
    _put(p1, old)
    witness = WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)
    folder = P1Folder(p1, ledger_id=LEDGER_ID, witness=witness)
    assert folder.uses_rolled_back == (1, 2)  # reported; the mark follows the folder
    folder.close()
    witness.close()
    decision, again = _reopen(chain, tmp_path)
    assert again.folder is not None
    assert again.folder.uses_rolled_back is None
    assert decision.ledger_rolled_back
    assert again.stopped
    mark = again.witness_folder.chain_mark("uses") if again.witness_folder else None
    assert mark is not None
    assert mark[0] == 1
    again.let_folders_go()


def test_n3_uses_unchanged_open_with_their_count(tmp_path: Path) -> None:
    chain = _on_folders(tmp_path)
    approved, body = _approve(chain)
    assert chain.call("run-1", approved, body=body).stage == "SENT"
    approval_id = str(approved.signed.approval.approval_id)
    chain.let_folders_go()
    _decision, again = _reopen(chain, tmp_path)
    assert again.folder is not None
    assert again.folder.approval_uses.uses(approval_id) == 1
    again.let_folders_go()


def test_n3_a_missing_uses_mark_is_refused(tmp_path: Path) -> None:
    chain = _on_folders(tmp_path)
    approved, body = _approve(chain)
    assert chain.call("run-1", approved, body=body).stage == "SENT"
    chain.let_folders_go()
    (tmp_path / "w" / pf.CHAIN_MARKS).unlink()
    with pytest.raises(P1FolderError) as raised:
        _reopen(chain, tmp_path)
    assert raised.value.reason == "MARK_MISSING"


def test_n3_a_held_use_is_appended_again(tmp_path: Path) -> None:
    """The use held with its mark, its line not written: appended again on opening."""

    class _FailUse(pf.FileOps):
        def write(self, fd: int, data: bytes) -> int:
            if data.startswith(b'{"approval_id"') and b'"use"' in data:
                raise OSError(5, "io error")
            return super().write(fd, data)

    witness = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    folder = P1Folder(
        _private(tmp_path, "p1"), ledger_id=LEDGER_ID, witness=witness, ops=_FailUse()
    )
    with pytest.raises(P1FolderError) as raised:
        folder.approval_uses.claim("appr-x", 1)
    assert raised.value.reason in ("WRITE_FAILED", "WRITE_OUTCOME_UNKNOWN")
    folder.close()
    witness.close()
    witness = WitnessFolder(tmp_path / "w", ledger_id=LEDGER_ID)
    folder = P1Folder(tmp_path / "p1", ledger_id=LEDGER_ID, witness=witness)
    assert folder.approval_uses.uses("appr-x") == 1
    assert not folder.approval_uses.claim("appr-x", 1)
    folder.close()
    witness.close()


def test_n3_the_uses_mark_names_the_ledger(tmp_path: Path) -> None:
    witness = WitnessFolder(_private(tmp_path, "w"), ledger_id=LEDGER_ID)
    folder = P1Folder(_private(tmp_path, "p1"), ledger_id=LEDGER_ID, witness=witness)
    assert folder.approval_uses.claim("appr-x", 2)
    seq, record_hash, held, ledger_seq = witness.chain_mark("uses") or (0, "", None, -1)
    assert (seq, held, ledger_seq) == (1, None, folder.ledger_store.head_seq)
    assert record_hash == folder.approval_uses._last
    folder.close()
    witness.close()


# ---------------------------------------------------------------- 4. note 1


def test_n1_the_book_owner_key_is_not_the_ledger_owner_key() -> None:
    w = world()
    ledger_owner = owner_signer()
    assert w.book.owner_key_id != ledger_owner.key_id
    seq = w.book.next_seq
    w.stop(ALL, "owner")
    resume = ledger_owner.sign(
        book_message(BOOK_ID, w.book.next_seq, "RESUME", resume_document(ALL))
    )
    assert _reason(lambda: w.resume_with(ALL, resume)) == "OWNER_SIGNATURE"
    assert w.book.stopped() == "owner"
    assert seq + 1 == w.book.next_seq


def test_n1_the_same_key_is_refused_when_the_book_is_made() -> None:
    ledger = HmacVerifier(b"w" * 32, owner_signer().key_id)
    same_bytes = HmacVerifier(b"w" * 32, "sns-owner-x")
    same_id = HmacVerifier(b"s" * 32, owner_signer().key_id)
    other = HmacVerifier(b"s" * 32, "sns-owner-x")
    for owner in (same_bytes, same_id):
        with pytest.raises(ValueError, match="ledger owner"):
            AccountBook(book_id=BOOK_ID, owner_verifier=owner, ledger_owner=ledger)
    AccountBook(book_id=BOOK_ID, owner_verifier=other, ledger_owner=ledger)
    assert same_bytes.fingerprint == ledger.fingerprint != other.fingerprint


# ---------------------------------------------------------------- 5. note 2


@pytest.mark.parametrize("code", BIDI)
def test_n2_direction_controls_are_refused(code: int) -> None:
    w = world()
    mark = chr(code)
    for draft in (
        _draft(text=f"{TEXTS[0]}{mark}\n{LABEL}"),
        Draft(account_id="acct-a", text=f"{TEXTS[1]}\n{LABEL}", title=f"t{mark}"),
        Draft(account_id="acct-b", text=f"{TEXTS[2]}\n{LABEL}", image_refs=(f"img://{mark}1",)),
        Draft(account_id="acct-a", text=f"{TEXTS[3]}\n{LABEL}", hashtags=(f"tag{mark}",)),
    ):
        assert "BIDI_CONTROL" in w.checker.reasons(draft)


def test_n2_plain_text_has_no_direction_finding() -> None:
    w = world()
    assert "BIDI_CONTROL" not in w.checker.reasons(_draft())


@pytest.mark.parametrize("code", INVISIBLE)
def test_n2_invisible_characters_are_marked_on_the_screen(code: int) -> None:
    from agent_core_harness.web import ApprovalWeb
    from sns_support.web_client import approve_on, get

    w = world()
    text = f"{TEXTS[0]}{chr(code)}\n{LABEL}"
    p = w.desk.propose(_draft(text=text), max_cost=5)
    web = ApprovalWeb(w.desk)
    page = get(web, f"/draft/{p.proposal_id}")
    shown = page.text.split("<pre>", 1)[1].split("</pre>", 1)[0]
    assert chr(code) not in shown
    assert f"U+{code:04X}" in shown
    assert f"見えない字: U+{code:04X} x1" in page.text
    listed = get(web, "/").text
    assert chr(code) not in listed
    assert f"U+{code:04X}" in listed
    sha = re.search(r'name="text_sha256" value="([0-9a-f]{64})"', page.text)
    assert sha is not None
    assert sha.group(1) == p.text_sha256  # the hash of the text itself
    assert chr(code) in p.shown_text
    assert approve_on(web, page, w.device).status == 200
    assert [w.publish(x).stage for x in w.desk.take_approved()] == ["SENT"]


# ---------------------------------------------------------------- 6. H12


def test_h12_a_form_from_another_origin_is_refused() -> None:
    from agent_core_harness.web import ApprovalWeb
    from sns_support.web_client import get, post_form

    w = world()
    p = w.desk.propose(_draft(), max_cost=5)
    web = ApprovalWeb(w.desk)
    page = get(web, f"/draft/{p.proposal_id}")
    path = f"/draft/{p.proposal_id}/reject"
    for origin in ("http://evil.test", "https://evil.test", "http://127.0.0.1.evil.test"):
        assert post_form(web, page, path, origin=origin).status == 403
        assert any(q.proposal_id == p.proposal_id for q in w.desk.pending())
    assert post_form(web, page, path).status == 200
    assert not any(q.proposal_id == p.proposal_id for q in w.desk.pending())
