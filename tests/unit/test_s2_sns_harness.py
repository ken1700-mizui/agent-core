"""S2: answers to S1's limits, and the approval screen.

1. The post log (with the day's count) and the account book are kept in the harness's
   own folder, in the form of G17's P1 folder: an append-only file per chain, each line
   joined to the one before it, fsynced, with a head mark. A restart keeps the count; a
   write that fails stops the harness (G18's rule).
2. The harness only verifies an ExactApproval: the key and the signing are the owner's
   device's (a Fake here). No harness object reaches a signing port, and an approval
   the harness makes is refused.
3. The stop has two levels, an account's and the whole SNS harness's, each set and
   lifted only by an owner-signed record of the book. It finishes the SNS Runs (their
   sends) and never touches the ledger (that is MONTH_STOP's).
4. The approval screen: a web page on loopback only. Approving on it has the device
   sign what the page showed, and the harness verify it.

Imports of S2's new parts are inside the tests (the red run is per test).
"""

from __future__ import annotations

import gc
import html
import re
import socket
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.signer import HmacSha256Signer
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft
from pre3a_support.chain import p1_signer

# the socket's own calls, taken before the test guard patches them (R12's fixture)
_SOCKET_INIT = socket.socket.__init__
_SOCKET_CALLS = {name: getattr(socket.socket, name) for name in ("connect", "connect_ex", "bind")}

LABEL = "[AI-assisted post]"
TEXTS = (
    "Morning light on the counter while the kettle warms up slowly.",
    "A quiet street market where every stall smells of citrus.",
    "Three small habits that keep a busy week calm and steady.",
    "The old bridge at dusk, painted orange by the last sun.",
)


def _reason(call: Any) -> str:
    with pytest.raises((HarnessRefusedError, SpendRefusedError)) as exc:
        call()
    return str(getattr(exc.value, "reason", exc.value))


def _draft(account_id: str = "acct-a", n: int = 0) -> Draft:
    images = ("img://1",) if account_id == "acct-b" else ()
    return Draft(account_id=account_id, text=f"{TEXTS[n]}\n{LABEL}", image_refs=images)


def _folder(tmp_path: Path) -> Path:
    path = tmp_path / "sns"
    path.mkdir(mode=0o700)
    return path


def _world(tmp_path: Path, **kw: Any) -> Any:
    from sns_support.world import world

    return world(folder=_folder(tmp_path), **kw)


# ---------------------------------------------------------------- 1. the folder


def test_r01_the_days_count_survives_a_restart(tmp_path: Path) -> None:
    w = _world(tmp_path)
    w.set_limit("acct-a", 2)
    for n in (0, 1):
        assert w.publish(w.approve(_draft(n=n))).stage == "SENT"
    w2 = w.reopen()
    assert w2.book.limit("acct-a") == 2
    assert w2.log.count("acct-a", w2.today()) == 2
    third = w2.approve(_draft(n=2))
    assert _reason(lambda: w2.publish(third)) == "DAILY_LIMIT"
    w2.chain.wall.t += timedelta(days=1)
    assert w2.publish(w2.approve(_draft(n=3))).stage == "SENT"


def test_r02_a_post_started_before_a_crash_counts_after_the_restart(tmp_path: Path) -> None:
    w = _world(tmp_path)
    w.set_limit("acct-a", 1)
    w.publisher._entrance = _Crash(w.folder)
    with pytest.raises(_CrashError):
        w.publish(w.approve(_draft()))
    w2 = w.reopen()
    assert [r["stage"] for r in w2.log.raw()] == ["STARTED"]
    assert _reason(lambda: w2.publish(w2.approve(_draft(n=1)))) == "DAILY_LIMIT"


class _CrashError(BaseException):
    pass


class _Crash:
    """The process ends while the entrance is asked: its folder goes with it."""

    def __init__(self, folder: Any) -> None:
        self.folder = folder

    def call(self, *args: Any, **kw: Any) -> Any:
        self.folder.close()
        raise _CrashError("the process ends here")


def test_r03_a_write_that_fails_stops_the_harness(tmp_path: Path) -> None:
    from agent_core_harness.store import FileOps

    class _FailPosts(FileOps):
        def write(self, fd: int, data: bytes) -> int:
            if b'"POST"' in data:
                raise OSError(28, "no space left")
            return super().write(fd, data)

    w = _world(tmp_path, ops=_FailPosts())
    before = w.sent_bytes()
    with pytest.raises(HarnessRefusedError):
        w.publish(w.approve(_draft()))
    assert w.sent_bytes() == before  # the write-ahead record failed: nothing sent
    assert w.folder.stopped == "WRITE_FAILED"
    assert _reason(lambda: w.publish(w.approve(_draft(n=1)))) == "STORE_STOPPED"
    assert _reason(lambda: w.set_limit("acct-a", 3)) == "STORE_STOPPED"
    w2 = w.reopen(ops=FileOps())
    assert w2.folder.stopped is None
    assert w2.publish(w2.approve(_draft(n=1))).stage == "SENT"


def test_r04_a_changed_line_or_a_missing_head_is_refused_on_open(tmp_path: Path) -> None:
    from agent_core_harness.store import SnsFolderError

    w = _world(tmp_path)
    assert w.publish(w.approve(_draft())).stage == "SENT"
    path = w.folder.path
    w.folder.close()
    posts = path / "posts.jsonl"
    data = posts.read_bytes()
    lines = data.splitlines(keepends=True)
    assert len(lines) == 2  # STARTED, then SENT
    # an earlier line changed: the next line's link no longer matches
    posts.write_bytes(lines[0].replace(b'"STARTED"', b'"REFUSED"') + lines[1])
    with pytest.raises(SnsFolderError) as exc:
        w.reopen()
    assert exc.value.reason == "CHAIN_BROKEN"
    # the last line changed: the head mark no longer matches
    posts.write_bytes(lines[0] + lines[1].replace(b'"SENT"', b'"GIVEN_BACK"'))
    with pytest.raises(SnsFolderError) as exc:
        w.reopen()
    assert exc.value.reason == "HEAD_MISMATCH"
    posts.write_bytes(data)
    (path / "book.head").unlink()
    with pytest.raises(SnsFolderError) as exc:
        w.reopen()
    assert exc.value.reason == "HEAD_MISSING"


# ---------------------------------------------------------------- 2. verify only


def test_r05_no_harness_object_reaches_a_signing_port() -> None:
    """Uses only what S1's world already had: on S1 the desk held the owner channel and
    the book the owner's signer (red); from S2 the harness holds verifiers only."""
    from agent_core.runtime.send_entrance import SendEntrance
    from agent_core.safety.approval import OwnerApprovalChannel
    from agent_core.spend.ledger import SpendLedger
    from sns_support.world import world

    w = world()
    roots = [w.desk, w.publisher, w.book, w.checker, w.budgeted, w.collector, w.planner]
    found = _reachable([*roots, w.writer], (SendEntrance, SpendLedger))
    signing = (OwnerApprovalChannel, HmacSha256Signer)
    signers = [type(o).__name__ for o in found if isinstance(o, signing)]
    assert signers == []
    with_sign = [
        type(o).__name__
        for o in found
        if not isinstance(o, type)
        and any(callable(getattr(o, n, None)) for n in ("approve", "sign", "sign_ledger"))
    ]
    assert with_sign == []
    device = getattr(w, "device", None)
    assert device is not None
    assert not any(o is device for o in found)


def test_r06_an_approval_the_harness_makes_is_refused(tmp_path: Path) -> None:
    from agent_core.safety.approval import OwnerApprovalChannel
    from agent_core.types.safety import SecretKey
    from agent_core_harness.approval import ApprovedPost, DeviceApproval

    w = _world(tmp_path)
    proposal = w.desk.propose(_draft(), max_cost=5)
    honest = w.device.sign(proposal.challenge())
    own_channel = OwnerApprovalChannel(SecretKey(b"h" * 32))  # a key the harness made
    made = DeviceApproval(
        approver_signature=honest.approver_signature,
        signed=own_channel.approve(proposal.approval),
    )
    assert _reason(lambda: w.desk.accept(proposal.proposal_id, made)) == "APPROVAL_SIGNATURE"
    # around the desk: the entrance refuses it as forged
    forged = ApprovedPost(request=proposal.request, draft=proposal.draft, signed=made.signed)
    outcome = w.publish(forged)
    assert (outcome.stage, outcome.reason) == ("APPROVAL", "FORGED")
    assert w.sent_bytes() == 0
    # the device's own approval goes
    sent = w.desk.accept(proposal.proposal_id, honest)
    assert w.publish(sent).stage == "SENT"
    # its approval under another text: refused before the entrance, and the sent post
    # still counts (its last record stays SENT)
    other = _draft(n=1)
    again = ApprovedPost(
        request=w.desk.request_for(other, max_cost=5), draft=other, signed=sent.signed
    )
    assert _reason(lambda: w.publish(again)) == "ALREADY_POSTED"
    assert w.log.count("acct-a", w.today()) == 1


def test_r16_the_desk_takes_only_the_approval_it_proposed(tmp_path: Path) -> None:
    from agent_core_harness.approval import DeviceApproval

    w = _world(tmp_path)
    first = w.desk.propose(_draft(), max_cost=5)
    second = w.desk.propose(_draft(), max_cost=5)  # the same post, its own approval id
    answer = w.device.sign(first.challenge())
    assert _reason(lambda: w.desk.accept(second.proposal_id, answer)) == "APPROVAL_MISMATCH"
    # another post's real approval, expected as such: its action is not this request's
    other = w.desk.propose(_draft(n=1), max_cost=5)
    signed_other = w.device.sign(other.challenge()).signed
    device = DeviceApproval(approver_signature=answer.approver_signature, signed=signed_other)
    assert (
        _reason(
            lambda: w.desk.verify(
                first.draft, first.request, device, expected=signed_other.approval
            )
        )
        == "APPROVAL_ACTION"
    )
    assert w.desk.take_approved() == ()
    assert w.publish(w.desk.accept(first.proposal_id, answer)).stage == "SENT"


# ---------------------------------------------------------------- 3. two stops


def test_r07_an_account_stop_leaves_the_other_account(tmp_path: Path) -> None:
    w = _world(tmp_path)
    ready_a = w.approve(_draft("acct-a"))
    waiting = w.desk.propose(_draft("acct-a", 3), max_cost=5)
    answer = w.device.sign(waiting.challenge())
    w.stop("acct-a", "a reply went wrong")
    assert _reason(lambda: w.desk.accept(waiting.proposal_id, answer)) == "ACCOUNT_STOPPED"
    assert _reason(lambda: w.publish(ready_a)) == "ACCOUNT_STOPPED"
    assert _reason(lambda: w.approve(_draft("acct-a", 1))) == "ACCOUNT_STOPPED"
    assert w.publish(w.approve(_draft("acct-b"))).stage == "SENT"
    assert "run-post-a" not in w.chain.entrance.open_runs
    w.resume("acct-a")
    assert _reason(lambda: w.publish(w.approve(_draft("acct-a", 1)))) == "NO_RUN"
    w.attach_run("acct-a", "run-post-a2")
    assert w.publish(w.approve(_draft("acct-a", 2))).stage == "SENT"


def test_r08_the_sns_stop_finishes_the_sns_runs_and_leaves_the_ledger(tmp_path: Path) -> None:
    w = _world(tmp_path)
    ready = w.approve(_draft())
    w.stop("ALL", "owner pressed stop")
    assert w.stops.stopped("acct-a") == w.stops.stopped() == "owner pressed stop"
    assert _reason(lambda: w.publish(ready)) == "SNS_STOPPED"
    assert _reason(lambda: w.publish(w.approve(_draft("acct-b")))) == "SNS_STOPPED"
    assert _reason(lambda: w.budgeted.complete("write x", max_cost=1)) == "SNS_STOPPED"
    open_runs = set(w.chain.entrance.open_runs)
    assert not open_runs & {"run-post-a", "run-post-b", "run-model"}
    assert w.chain.ledger.spending_stopped is None
    assert w.chain.entrance.stopped is None
    # a Run outside the SNS harness still sends
    assert w.other_call().stage == "SENT"


def test_r09_a_stop_or_a_resume_needs_the_owners_signature(tmp_path: Path) -> None:
    from agent_core_harness.accounts import book_message, stop_document

    w = _world(tmp_path)
    document = stop_document("ALL", "not the owner")
    seq = w.book.next_seq
    for signer in (w.approver_signer("acct-a"), p1_signer()):
        sig = signer.sign(book_message(w.book.book_id, seq, "STOP", document))
        assert _reason(lambda sig=sig: w.stop_with("ALL", "not the owner", sig)) in {
            "OWNER_SIGNATURE",
            "OWNER_KEY_IS_P1",
        }
    assert w.stops.stopped() is None
    w.stop("ALL", "owner")
    bad = w.approver_signer("acct-a").sign(
        book_message(w.book.book_id, w.book.next_seq, "RESUME", {"scope": "ALL"})
    )
    assert _reason(lambda: w.resume_with("ALL", bad)) == "OWNER_SIGNATURE"
    assert w.stops.stopped() == "owner"


def test_r10_a_stop_survives_a_restart(tmp_path: Path) -> None:
    w = _world(tmp_path)
    w.stop("acct-b", "pause b")
    w2 = w.reopen()
    assert w2.stops.stopped("acct-b") == "pause b"
    assert _reason(lambda: w2.approve(_draft("acct-b"))) == "ACCOUNT_STOPPED"
    assert w2.publish(w2.approve(_draft("acct-a"))).stage == "SENT"


def test_r11_a_post_waiting_at_the_pep_is_not_sent_after_an_account_stop(
    tmp_path: Path,
) -> None:
    w = _world(tmp_path)
    ready = w.approve(_draft())
    sends: list[int] = []
    w.stop_during_check("acct-a", "stop while waiting", sends)
    outcome = w.publish(ready)
    assert (outcome.stage, outcome.reason) == ("PERMIT", "RUN_FINISHED")
    assert (sends, w.sent_bytes()) == ([], 0)
    assert w.chain.ledger.spending_stopped is None


# ---------------------------------------------------------------- 4. the screen


def test_r12_the_screen_opens_on_loopback_only(tmp_path: Path, own_addresses: Any) -> None:
    from agent_core_harness.web import ApprovalWeb
    from sns_support.web_client import get, loopback_request

    w = _world(tmp_path)
    refused = ("0.0.0.0", "", "192.0.2.10", "::", "localhost", "example.test")  # noqa: S104
    for host in refused:
        assert _reason(lambda host=host: ApprovalWeb(w.desk, host=host)) == "NOT_LOOPBACK"
    assert _reason(lambda: ApprovalWeb(w.desk, port=70000)) == "BAD_PORT"
    with ApprovalWeb(w.desk) as web:
        host, port = web.address
        assert host == "127.0.0.1"
        assert port > 0
        assert loopback_request(web, (host, port), f"{host}:{port}").status == 200
        assert loopback_request(web, (host, port), "evil.example").status == 421
        assert loopback_request(web, (host, port), f"localhost:{port}").status == 200
        outward = [a for a in own_addresses if not a.startswith("127.")]
        assert outward, "this machine has no address but loopback: nothing to try"
        for address in outward:  # the screen is not on this machine's other addresses
            with pytest.raises(ConnectionRefusedError):
                loopback_request(web, (address, port), f"{address}:{port}")
    # the handler alone (as the tests below use it) answers the same
    web = ApprovalWeb(w.desk)
    assert get(web, "/").status == 200
    assert get(web, "/", host="evil.example").status == 421


@pytest.fixture
def own_addresses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """R12 only: TCP sockets to this machine's own addresses (``/proc/net/fib_trie``'s
    LOCAL ones and ``::1``); every other address stays refused as the test guard does
    (``tests/conftest.py`` is not changed: this narrows its rule for one test)."""
    text = Path("/proc/net/fib_trie").read_text(encoding="ascii")
    found = re.findall(r"\|-- ([0-9.]+)\n\s+/32 host LOCAL", text)
    own = sorted(set(found) | {"127.0.0.1"})
    allowed = {*own, "::1"}

    def init(self: socket.socket, family: Any = -1, *args: Any, **kwargs: Any) -> None:
        if family not in (socket.AF_UNIX, socket.AF_INET, socket.AF_INET6):
            raise RuntimeError("network access is blocked in Agent Core tests")
        _SOCKET_INIT(self, family, *args, **kwargs)

    def only_own(original: Any) -> Any:
        def call(self: socket.socket, address: Any) -> Any:
            if self.family != socket.AF_UNIX and address[0] not in allowed:
                raise RuntimeError("network access is blocked in Agent Core tests")
            return original(self, address)

        return call

    monkeypatch.setattr(socket.socket, "__init__", init)
    for name, original in _SOCKET_CALLS.items():
        monkeypatch.setattr(socket.socket, name, only_own(original))
    return own


def test_r13_approving_on_the_screen_signs_on_the_device(tmp_path: Path) -> None:
    from agent_core_harness.web import ApprovalWeb
    from sns_support.web_client import approve_on, get

    w = _world(tmp_path)
    proposal = w.desk.propose(_draft(), max_cost=5)
    web = ApprovalWeb(w.desk)  # answered over socket pairs (the test guard)
    listing = get(web, "/")
    assert proposal.proposal_id in listing.text
    page = get(web, f"/draft/{proposal.proposal_id}")
    for part in (TEXTS[0], LABEL, "threads-a", "acct-a", proposal.text_sha256):
        assert part in page.text
    assert f"<pre>{html.escape(proposal.shown_text)}</pre>" in page.text  # all of it
    assert 'name="viewport"' in page.text
    answer = approve_on(web, page, w.device)
    assert answer.status == 200
    approved = w.desk.take_approved()
    assert [a.draft for a in approved] == [proposal.draft]
    assert approved[0].text_sha256 == proposal.text_sha256
    assert w.publish(approved[0]).stage == "SENT"


def test_r14_the_screen_cannot_change_the_text_it_showed(tmp_path: Path) -> None:
    from agent_core_harness.web import ApprovalWeb
    from sns_support.web_client import approve_on, get

    w = _world(tmp_path)
    proposal = w.desk.propose(_draft(), max_cost=5)
    web = ApprovalWeb(w.desk)  # answered over socket pairs (the test guard)
    page = get(web, f"/draft/{proposal.proposal_id}")
    # the text changes on the harness's side after the page was shown
    _swap_text(w.desk, proposal.proposal_id, f"{TEXTS[3]}\n{LABEL}")
    answer = approve_on(web, page, w.device)
    assert answer.status == 409
    assert "TEXT_CHANGED" in answer.text
    assert w.desk.take_approved() == ()
    # the device itself refuses a challenge whose text is not the body's
    fresh = w.desk.propose(_draft(n=1), max_cost=5)
    challenge = fresh.challenge()
    challenge["shown_text"] = "something else\n" + LABEL
    assert _reason(lambda: w.device.sign(challenge)) == "DEVICE_TEXT_MISMATCH"


def test_r15_reject_and_revise_on_the_screen(tmp_path: Path) -> None:
    from agent_core_harness.web import ApprovalWeb
    from sns_support.web_client import get, post_form

    w = _world(tmp_path)
    first = w.desk.propose(_draft(), max_cost=5)
    second = w.desk.propose(_draft("acct-b"), max_cost=5)
    web = ApprovalWeb(w.desk)  # answered over socket pairs (the test guard)
    page = get(web, f"/draft/{first.proposal_id}")
    revised = post_form(
        web, page, f"/draft/{first.proposal_id}/revise", text=f"{TEXTS[2]}\n{LABEL}"
    )
    assert revised.status == 200
    page_b = get(web, f"/draft/{second.proposal_id}")
    assert post_form(web, page_b, f"/draft/{second.proposal_id}/reject").status == 200
    no_token = post_form(web, page_b, f"/draft/{second.proposal_id}/reject", token="x")  # noqa: S106
    assert no_token.status == 403
    pending = w.desk.pending()
    assert [p.draft.text for p in pending] == [f"{TEXTS[2]}\n{LABEL}"]
    assert pending[0].proposal_id != first.proposal_id


# ---------------------------------------------------------------- helpers


def _swap_text(desk: Any, proposal_id: str, text: str) -> None:
    """A harness that changes the waiting proposal behind the page (made consistent:
    a new body, request and approval under the old id)."""
    old = desk.proposal(proposal_id)
    new = desk.propose(replace(old.draft, text=text), max_cost=old.request.max_cost)
    desk.reject(new.proposal_id)
    desk._pending[proposal_id] = new


def _reachable(roots: list[object], boundaries: tuple[type, ...]) -> list[object]:
    """Every object reachable from ``roots`` through attributes, containers, closures
    and bound methods, stopping at ``boundaries`` (P1's parts: another process)."""
    seen: dict[int, object] = {}
    todo = list(roots)
    while todo:
        obj = todo.pop()
        if id(obj) in seen or isinstance(obj, (str, bytes, int, float, bool, type(None))):
            continue
        if isinstance(obj, type) or type(obj).__name__ == "module":
            continue
        seen[id(obj)] = obj
        if isinstance(obj, boundaries):
            continue
        if isinstance(obj, dict):
            todo.extend(obj.keys())
            todo.extend(obj.values())
            continue
        if isinstance(obj, (list, tuple, set, frozenset)):
            todo.extend(obj)
            continue
        closure = getattr(obj, "__closure__", None)
        if closure:
            todo.extend(c.cell_contents for c in closure)
        bound = getattr(obj, "__self__", None)
        if bound is not None:
            todo.append(bound)
        if hasattr(obj, "__dict__"):
            todo.extend(vars(obj).values())
        for slot in getattr(type(obj), "__slots__", ()):
            if hasattr(obj, slot):
                todo.append(getattr(obj, slot))
        if not hasattr(obj, "__dict__") and not getattr(type(obj), "__slots__", ()):
            todo.extend(gc.get_referents(obj))
    return list(seen.values())
