"""pre-3a G07: the admin channel to the independent ledger (E 41, E.Z46).

P3's side (``agent_core_egress.ledger_admin``) decides the answer to one request
from the peer's credentials and the request bytes: only the P1 user, typed
messages only, limits on count, size and time, only reads and safe-side records
while stopped, an audit record (without the entry) for every operation, and a
conditional append through the backend port.

P1's side (``agent_core.spend.admin_client``) stands in for the G02 store: it
builds the messages and maps the answers onto the store's results and errors, so
the G02 ledger re-reads after a lost answer and refuses to go on when it cannot
confirm a record.

The end-to-end tests run over a real AF_UNIX socket pair and the kernel's
``SO_PEERCRED`` (no root, no file or network address). Cost: $0.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.spend import admin_client
from agent_core.spend.admin_client import (
    AdminLinkLostError,
    AdminLinkNotSentError,
    LedgerAdminStore,
)
from agent_core.spend.chain import GENESIS_HASH, entry_hash, seal
from agent_core.spend.errors import SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.store import (
    AppendStatus,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import (
    Allocate,
    EnvelopeClose,
    EnvelopeOpen,
    SignedEntry,
)
from agent_core_egress import ledger_admin
from agent_core_egress.ledger_admin import (
    BackendAppendResult,
    BackendReadError,
    LedgerAdminService,
    PeerCred,
)
from pre3a_support.admin_fakes import CallableLink, FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.egress_fakes import FakeClock
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

REPO_ROOT = Path(__file__).resolve().parents[2]
P1_UID = os.getuid()
OTHER_UID = P1_UID + 1
PROTO = "agent-core/v1/ledger-admin"
DEC = "2026-12"
CANARY_RUN = "run-canary-5531"


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1")


class Stop:
    def __init__(self) -> None:
        self.stopped = False
        self.error = False

    def __call__(self) -> bool:
        if self.error:
            raise RuntimeError("stop state unreadable")
        return self.stopped


class Rig:
    def __init__(self, *, p1_uid: int = P1_UID, store: FakeSpendStore | None = None) -> None:
        self.backend = FakeBackend(store)
        self.audit = FakeAudit()
        self.clock = FakeClock()
        self.stop = Stop()
        self.service = LedgerAdminService(
            backend=self.backend,
            audit=self.audit,
            clock=self.clock,
            p1_uid=p1_uid,
            is_stopped=self.stop,
        )
        self.link = SocketPairLink(self.service)
        self.client = LedgerAdminStore(self.link)
        # G16: some tests fill the store before this handle first reads it
        self.ledger = SpendLedger(store=self.client, signer=_p1(), start=applied_restart())

    @property
    def store(self) -> FakeSpendStore:
        return self.backend.store

    def ask(self, request: bytes, *, uid: int = P1_UID, pid: int = 4242) -> dict[str, Any]:
        answer = self.service.handle(PeerCred(pid=pid, uid=uid, gid=100), request)
        decoded: dict[str, Any] = json.loads(answer)
        return decoded


def _enc(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _raw(seq: int = 1, kind: str = "ALLOCATE", key: str | None = None) -> dict[str, Any]:
    return {
        "seq": seq,
        "prev_hash": GENESIS_HASH,
        "idempotency_key": key if key is not None else f"k-{seq}",
        "body": {"kind": kind},
        "signature": {"key_id": "spend-test-1", "value": "0" * 64},
    }


def _append_req(entry: dict[str, Any], expected: int | Any = None, key: str | None = None) -> bytes:
    return _enc(
        {
            "proto": PROTO,
            "op": "LEDGER_APPEND_CONDITIONAL",
            "entry": entry,
            "expected_head_seq": entry["seq"] - 1 if expected is None else expected,
            "idempotency_key": entry["idempotency_key"] if key is None else key,
        }
    )


def _read_req(from_seq: int | Any = 1) -> bytes:
    return _enc({"proto": PROTO, "op": "LEDGER_READ", "from_seq": from_seq})


def _opens(n: int) -> list[SignedEntry]:
    entries: list[SignedEntry] = []
    prev = GENESIS_HASH
    for i in range(1, n + 1):
        body = EnvelopeOpen(
            envelope_id=f"env-{i}", env_id=f"e-{i}", month=DEC, amount=10, monthly_cap=100
        )
        e = seal(seq=i, prev_hash=prev, body=body, signer=_p1())
        entries.append(e)
        prev = entry_hash(e)
    return entries


def _open(ledger: SpendLedger, n: int = 1) -> SignedEntry:
    return ledger.open_envelope(
        envelope_id=f"env-{n}", env_id=f"env-{n}", month=DEC, amount=200, monthly_cap=1000
    )


def _alloc(ledger: SpendLedger, n: int = 1, run_id: str | None = None) -> SignedEntry:
    return ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=run_id if run_id is not None else f"run-{n}",
        env_id="env-1",
        month=DEC,
        amount_max=100,
    )


def _appended(head: int = 1) -> Callable[[], BackendAppendResult]:
    return lambda: BackendAppendResult(status="APPENDED", head_seq=head, existing=None)


def _refusal(answer: dict[str, Any]) -> str:
    assert answer["answer"] == "REFUSED", answer
    reason: str = answer["reason"]
    return reason


# ------------------------------------------------------------------ the channel end to end


def test_an_append_through_the_socket_pair_is_stored_and_audited() -> None:
    rig = Rig()
    entry = _open(rig.ledger)
    assert rig.store.entries == [entry]
    assert [p.uid for p in rig.link.peers] == [P1_UID] * len(rig.link.peers)
    assert all(p.pid == os.getpid() for p in rig.link.peers)
    stages = [(r.stage, r.op, r.answer) for r in rig.audit.records]
    assert ("ATTEMPT", "LEDGER_APPEND_CONDITIONAL", None) in stages
    assert ("OUTCOME", "LEDGER_APPEND_CONDITIONAL", "APPEND_RESULT") in stages
    assert ("OUTCOME", "LEDGER_READ", "READ_RESULT") in stages


def test_the_two_sides_use_the_same_wire_constants() -> None:
    assert admin_client.PROTO == ledger_admin.PROTO == PROTO
    assert admin_client.MAX_REQUEST_BYTES == ledger_admin.MAX_REQUEST_BYTES == 64 * 1024
    assert admin_client.MAX_ANSWER_BYTES == ledger_admin.MAX_ANSWER_BYTES == 1024 * 1024
    assert ledger_admin.MAX_READ_ENTRIES == 256
    assert ledger_admin.READ_RATE_LIMIT == 60  # G06d: reads and appends counted apart
    assert ledger_admin.APPEND_RATE_LIMIT == 60
    assert ledger_admin.RATE_WINDOW_S == 3600.0
    assert ledger_admin.REQUEST_TIME_LIMIT_S == 10.0


def test_a_read_is_paged_by_256_and_the_client_reads_every_page() -> None:
    rig = Rig()
    entries = _opens(300)
    for e in entries:
        rig.store.raw_append(e)
    first = rig.ask(_read_req(1))
    assert first["answer"] == "READ_RESULT"
    assert len(first["entries"]) == 256
    assert first["complete"] is False
    second = rig.ask(_read_req(257))
    assert len(second["entries"]) == 44
    assert second["complete"] is True
    assert rig.client.read(1) == tuple(entries)
    assert rig.link.exchanges == 2


def test_exactly_256_records_come_in_one_complete_page() -> None:
    rig = Rig()
    for e in _opens(256):
        rig.store.raw_append(e)
    answer = rig.ask(_read_req(1))
    assert len(answer["entries"]) == 256
    assert answer["complete"] is True


def test_the_ledger_folds_through_the_channel() -> None:
    rig = Rig()
    _open(rig.ledger)
    _alloc(rig.ledger)
    state = rig.ledger.state()
    assert state.head_seq == 2


# ------------------------------------------------------------------ message shape


READ = "LEDGER_READ"
DUP_KEY = b'{"proto":"%s","op":"LEDGER_READ","from_seq":1,"from_seq":2}' % PROTO.encode()
NAN = b'{"proto":"%s","op":"LEDGER_READ","from_seq":NaN}' % PROTO.encode()


@pytest.mark.parametrize(
    "request_bytes",
    [
        pytest.param(DUP_KEY, id="duplicate-key"),
        pytest.param(NAN, id="nan"),
        pytest.param(_read_req(True), id="bool-as-int"),
        pytest.param(_read_req(1.0), id="float"),
        pytest.param(_read_req(0), id="from-seq-zero"),
        pytest.param(_read_req(2**63), id="from-seq-too-big"),
        pytest.param(_enc({"proto": PROTO, "op": READ, "from_seq": 1, "x": 1}), id="extra"),
        pytest.param(_enc({"proto": "other/v1", "op": "LEDGER_READ", "from_seq": 1}), id="proto"),
        pytest.param(_enc({"proto": PROTO, "op": "LEDGER_DELETE", "from_seq": 1}), id="op"),
        pytest.param(_enc({"proto": PROTO, "op": "LEDGER_READ"}), id="missing"),
        pytest.param(b"\xff\xfe", id="not-utf8"),
        pytest.param(b"[1,2]", id="not-object"),
        pytest.param(b"", id="empty"),
        pytest.param(_append_req(_raw(1, kind="DROP_TABLE")), id="unknown-kind"),
        pytest.param(_append_req(_raw(1), expected=True), id="expected-bool"),
        pytest.param(_append_req(_raw(1), expected=-1), id="expected-negative"),
        pytest.param(
            _enc({"proto": PROTO, "op": "LEDGER_APPEND_CONDITIONAL", "entry": [1],
                  "expected_head_seq": 0, "idempotency_key": "k"}),
            id="entry-not-object",
        ),
        pytest.param(_append_req({**_raw(1), "body": "ALLOCATE"}), id="body-not-object"),
        pytest.param(_append_req({**_raw(1), "seq": True}), id="entry-seq-bool"),
        pytest.param(_append_req(_raw(1), key="k" * 201), id="key-too-long"),
    ],
)  # fmt: skip
def test_a_malformed_request_is_refused_before_the_backend(request_bytes: bytes) -> None:
    rig = Rig()
    assert _refusal(rig.ask(request_bytes)) == "BAD_REQUEST"
    assert rig.backend.calls == []


def test_a_key_that_differs_from_the_entry_key_is_refused() -> None:
    rig = Rig()
    assert _refusal(rig.ask(_append_req(_raw(1), key="k-other"))) == "KEY_MISMATCH"
    assert rig.backend.calls == []


@pytest.mark.parametrize("expected", [1, 5])
def test_an_entry_not_next_to_the_expected_head_is_refused(expected: int) -> None:
    rig = Rig()
    assert _refusal(rig.ask(_append_req(_raw(1), expected=expected))) == "SEQ_MISMATCH"
    assert rig.backend.calls == []


# ------------------------------------------------------------------ the peer


def test_a_peer_that_is_not_the_p1_user_is_refused_over_the_real_socket() -> None:
    rig = Rig(p1_uid=OTHER_UID)
    entry = _opens(1)[0]
    with pytest.raises(StoreWriteError, match="PEER_NOT_P1"):
        rig.client.append_conditional(entry, 0)
    with pytest.raises(StoreReadError):
        rig.client.read(1)
    with pytest.raises(SpendStoreError):
        _open(rig.ledger)
    assert rig.backend.calls == []
    assert rig.store.entries == []
    assert {p.uid for p in rig.link.peers} == {P1_UID}


def test_the_peer_is_checked_by_uid_not_by_pid() -> None:
    rig = Rig()
    assert _refusal(rig.ask(_read_req(1), uid=OTHER_UID, pid=P1_UID)) == "PEER_NOT_P1"
    assert rig.ask(_read_req(1), uid=P1_UID, pid=OTHER_UID + 7)["answer"] == "READ_RESULT"


def test_requests_of_other_peers_do_not_use_p1s_count() -> None:
    rig = Rig()
    for _ in range(100):
        assert _refusal(rig.ask(_read_req(1), uid=OTHER_UID)) == "PEER_NOT_P1"
    for _ in range(60):
        assert rig.ask(_read_req(1))["answer"] == "READ_RESULT"


# ------------------------------------------------------------------ the count limit


def test_the_61st_request_in_an_hour_is_refused_before_the_backend() -> None:
    rig = Rig()
    for _ in range(60):
        assert rig.ask(_read_req(1))["answer"] == "READ_RESULT"
    calls = len(rig.backend.calls)
    assert _refusal(rig.ask(_read_req(1))) == "RATE_LIMITED"
    assert len(rig.backend.calls) == calls


def test_a_request_leaves_the_window_exactly_an_hour_later_and_refusals_are_not_counted() -> None:
    rig = Rig()
    for _ in range(60):
        rig.ask(_read_req(1))
    rig.clock.advance(3599.999)
    assert _refusal(rig.ask(_read_req(1))) == "RATE_LIMITED"
    rig.clock.advance(0.001)
    for _ in range(60):
        assert rig.ask(_read_req(1))["answer"] == "READ_RESULT"
    assert _refusal(rig.ask(_read_req(1))) == "RATE_LIMITED"


def test_a_request_refused_after_the_count_still_counts() -> None:
    rig = Rig()
    for _ in range(60):
        assert _refusal(rig.ask(b"not json")) == "BAD_REQUEST"
    # G06d: a request of no known op counts as an append (reads are counted apart).
    assert _refusal(rig.ask(_append_req(_raw(1, kind="ENVELOPE_OPEN")))) == "RATE_LIMITED"


# ------------------------------------------------------------------ the size limit


def test_a_request_of_exactly_64_kib_passes_the_size_check_and_one_more_byte_does_not() -> None:
    rig = Rig()
    body = _read_req(1)
    exact = body + b" " * (64 * 1024 - len(body))
    assert len(exact) == 64 * 1024
    assert rig.ask(exact)["answer"] == "READ_RESULT"
    assert _refusal(rig.ask(exact + b" ")) == "TOO_LARGE"


def test_the_client_does_not_send_a_request_over_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    link = CallableLink(lambda _: b"")
    client = LedgerAdminStore(link)
    # G06d: a read asks from the record after the kept ones (here seq 1), so the limit
    # is set below the size of that read request.
    monkeypatch.setattr(admin_client, "MAX_REQUEST_BYTES", 50)
    with pytest.raises(StoreWriteError, match="TOO_LARGE"):
        client.append_conditional(_opens(1)[0], 0)
    with pytest.raises(StoreReadError):
        client.read(1)
    assert link.requests == []


# ------------------------------------------------------------------ while stopped


@pytest.mark.parametrize(
    "kind",
    ["ALLOCATE", "ENVELOPE_OPEN", "RELEASE", "HOLD_NEXT_MONTH", "HOLD_SETTLE", "MONTH_RESUME"],
)
def test_while_stopped_records_that_are_not_safe_side_are_refused(kind: str) -> None:
    rig = Rig()
    rig.stop.stopped = True
    assert _refusal(rig.ask(_append_req(_raw(1, kind=kind)))) == "STOPPED"
    assert rig.backend.calls == []


@pytest.mark.parametrize("kind", ["ENVELOPE_CLOSE", "CHARGE", "MONTH_STOP"])
def test_while_stopped_safe_side_records_are_appended(kind: str) -> None:
    rig = Rig()
    rig.stop.stopped = True
    entry = _raw(1, kind=kind)
    rig.backend.append_hooks.append(_appended())
    rig.backend.read_hooks.append(lambda: [entry])  # G06d (Q10 4): P3 reads the record back
    answer = rig.ask(_append_req(entry))
    assert answer["answer"] == "APPEND_RESULT"
    assert answer["status"] == "APPENDED"
    assert rig.backend.calls == [("append", 0), ("read", 1)]


def test_while_stopped_reads_are_allowed() -> None:
    rig = Rig()
    rig.stop.stopped = True
    assert rig.ask(_read_req(1))["answer"] == "READ_RESULT"


def test_an_unreadable_stop_state_counts_as_stopped() -> None:
    rig = Rig()
    rig.stop.error = True
    assert _refusal(rig.ask(_append_req(_raw(1, kind="ALLOCATE")))) == "STOPPED"
    assert rig.backend.calls == []
    assert rig.ask(_read_req(1))["answer"] == "READ_RESULT"


def test_while_stopped_the_ledger_cannot_allocate_but_can_close() -> None:
    rig = Rig()
    _open(rig.ledger)
    rig.stop.stopped = True
    with pytest.raises(SpendStoreError, match="WRITE_FAILED"):
        _alloc(rig.ledger)
    rig.ledger.close_envelope(envelope_id="env-1")
    kinds = [e.body.kind for e in rig.store.entries]
    assert kinds == ["ENVELOPE_OPEN", "ENVELOPE_CLOSE"]


# ------------------------------------------------------------------ audit


def test_no_backend_call_when_the_attempt_cannot_be_audited() -> None:
    rig = Rig()
    rig.audit.fail.append(True)
    assert _refusal(rig.ask(_read_req(1))) == "AUDIT_UNAVAILABLE"
    rig.audit.fail.append(True)
    entry = _opens(1)[0].model_dump(mode="json")
    assert _refusal(rig.ask(_append_req(entry))) == "AUDIT_UNAVAILABLE"
    assert rig.backend.calls == []
    assert rig.store.entries == []


def test_the_audit_never_holds_the_entry() -> None:
    rig = Rig()
    _open(rig.ledger)
    entry = _alloc(rig.ledger, run_id=CANARY_RUN)
    text = repr(rig.audit.records)
    assert CANARY_RUN not in text
    assert entry.signature.value not in text
    assert entry.prev_hash not in text
    keys = {r.idempotency_key for r in rig.audit.records}
    assert "alloc:alloc-1" in keys
    assert {r.kind for r in rig.audit.records if r.op == "LEDGER_APPEND_CONDITIONAL"} >= {
        "ALLOCATE"
    }


def test_an_append_whose_outcome_cannot_be_audited_is_answered_as_unknown() -> None:
    rig = Rig()
    entry = _opens(1)[0].model_dump(mode="json")
    rig.audit.fail.extend([False, True])
    answer = rig.ask(_append_req(entry))
    assert answer == {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": "AUDIT_UNAVAILABLE"}
    assert len(rig.store.entries) == 1


def test_a_read_whose_outcome_cannot_be_audited_is_refused() -> None:
    rig = Rig()
    rig.audit.fail.extend([False, True])
    assert _refusal(rig.ask(_read_req(1))) == "AUDIT_UNAVAILABLE"


def test_the_ledger_confirms_an_append_whose_outcome_audit_failed() -> None:
    rig = Rig()
    _open(rig.ledger)
    # The read writes 2 records; the append's attempt is written, its outcome is not.
    rig.audit.fail.extend([False, False, False, True])
    entry = _alloc(rig.ledger)
    assert rig.store.entries[-1] == entry
    assert len(rig.store.entries) == 2


def test_a_refusal_stays_a_refusal_when_its_audit_fails() -> None:
    rig = Rig()
    rig.audit.fail.append(True)
    assert _refusal(rig.ask(_read_req(1), uid=OTHER_UID)) == "PEER_NOT_P1"


def test_refusals_are_audited() -> None:
    rig = Rig()
    rig.ask(_read_req(1), uid=OTHER_UID)
    rig.ask(b"nope")
    got = [(r.stage, r.reason, r.peer_uid) for r in rig.audit.records]
    assert got == [("REFUSED", "PEER_NOT_P1", OTHER_UID), ("REFUSED", "BAD_REQUEST", P1_UID)]


# ------------------------------------------------------------------ backend outcomes


def test_a_backend_write_failure_is_a_refusal_and_the_ledger_stops() -> None:
    rig = Rig()
    _open(rig.ledger)
    rig.store.append_faults.append("fail")
    with pytest.raises(SpendStoreError, match="WRITE_FAILED"):
        _alloc(rig.ledger)
    assert len(rig.store.entries) == 1


def test_a_lost_backend_answer_is_unknown_and_the_ledger_confirms_by_reading() -> None:
    rig = Rig()
    entry = _opens(1)[0].model_dump(mode="json")
    rig.store.append_faults.append("unknown_after")
    answer = rig.ask(_append_req(entry))
    assert answer == {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": "LOST"}
    rig2 = Rig()
    _open(rig2.ledger)
    rig2.store.append_faults.append("unknown_after")
    got = _alloc(rig2.ledger)
    assert rig2.store.entries[-1] == got
    assert len(rig2.store.entries) == 2


def test_an_unexpected_backend_error_on_append_is_unknown() -> None:
    rig = Rig()
    rig.backend.other_error_next = True
    entry = _opens(1)[0].model_dump(mode="json")
    answer = rig.ask(_append_req(entry))
    assert answer == {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": "BACKEND_ERROR"}


@pytest.mark.parametrize(
    "result",
    [
        BackendAppendResult(status="DUPLICATE", head_seq=1, existing=None),
        BackendAppendResult(status="APPENDED", head_seq=1, existing={"seq": 1}),
        BackendAppendResult(status="MAYBE", head_seq=1, existing=None),
        BackendAppendResult(status="APPENDED", head_seq=True, existing=None),
        BackendAppendResult(status="APPENDED", head_seq=-1, existing=None),
        BackendAppendResult(status="DUPLICATE", head_seq=1, existing=[1]),  # type: ignore[arg-type]
    ],
)
def test_a_malformed_backend_answer_is_unknown(result: BackendAppendResult) -> None:
    rig = Rig()
    rig.backend.append_hooks.append(lambda: result)
    entry = _opens(1)[0].model_dump(mode="json")
    answer = rig.ask(_append_req(entry))
    assert answer == {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": "BAD_BACKEND_ANSWER"}


def _slow_append(clock: FakeClock, seconds: float) -> Callable[[], BackendAppendResult]:
    def hook() -> BackendAppendResult:
        clock.advance(seconds)
        return BackendAppendResult(status="APPENDED", head_seq=1, existing=None)

    return hook


def test_an_append_of_exactly_10_seconds_is_answered_and_a_slower_one_is_unknown() -> None:
    rig = Rig()
    entry = _opens(1)[0].model_dump(mode="json")
    rig.backend.append_hooks.append(_slow_append(rig.clock, 10.0))
    rig.backend.read_hooks.append(lambda: [entry])  # G06d (Q10 4): P3 reads the record back
    assert rig.ask(_append_req(entry))["status"] == "APPENDED"
    rig.backend.append_hooks.append(_slow_append(rig.clock, 10.001))
    answer = rig.ask(_append_req(entry))
    assert answer == {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": "TIMEOUT"}


def test_a_read_over_10_seconds_is_refused() -> None:
    rig = Rig()

    def slow() -> None:
        rig.clock.advance(10.5)

    rig.backend.read_hooks.append(slow)
    assert _refusal(rig.ask(_read_req(1))) == "TIMEOUT"


def test_backend_read_failures_are_refusals() -> None:
    rig = Rig()
    rig.store.read_faults.append("fail")
    assert _refusal(rig.ask(_read_req(1))) == "UNAVAILABLE"

    def boom() -> None:
        raise RuntimeError("other")

    rig.backend.read_hooks.append(boom)
    assert _refusal(rig.ask(_read_req(1))) == "UNAVAILABLE"
    rig.backend.read_hooks.append(lambda: ["not an object"])  # type: ignore[list-item]
    assert _refusal(rig.ask(_read_req(1))) == "UNAVAILABLE"


def test_a_read_answer_over_1_mib_is_refused() -> None:
    rig = Rig()
    big = [{"pad": "x" * 8000, "seq": i} for i in range(1, 140)]
    rig.backend.read_hooks.append(lambda: big)
    assert _refusal(rig.ask(_read_req(1))) == "ANSWER_TOO_LARGE"


def test_an_internal_error_is_answered_as_unknown_and_not_raised() -> None:
    rig = Rig()

    def broken() -> float:
        raise RuntimeError("clock")

    rig.clock.now = broken  # type: ignore[method-assign]
    answer = rig.ask(_read_req(1))
    assert answer == {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": "INTERNAL"}


# ------------------------------------------------------------------ P1's client


def _answer(**fields: Any) -> bytes:
    return _enc({"proto": PROTO, **fields})


def _client(answer: bytes | Callable[[bytes], bytes]) -> tuple[LedgerAdminStore, CallableLink]:
    fn = answer if callable(answer) else (lambda _: answer)
    link = CallableLink(fn)
    return LedgerAdminStore(link), link


def test_a_refusal_is_a_write_error_after_one_exchange() -> None:
    client, link = _client(_answer(answer="REFUSED", reason="STOPPED"))
    with pytest.raises(StoreWriteError, match="STOPPED"):
        client.append_conditional(_opens(1)[0], 0)
    assert len(link.requests) == 1


def test_an_unknown_answer_is_an_unknown_outcome() -> None:
    client, _ = _client(_answer(answer="OUTCOME_UNKNOWN", reason="LOST"))
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(_opens(1)[0], 0)


def _raising(exc: Exception) -> Callable[[bytes], bytes]:
    def fn(_: bytes) -> bytes:
        raise exc

    return fn


def test_a_lost_answer_is_unknown_and_a_request_not_sent_is_a_write_error() -> None:
    client, _ = _client(_raising(AdminLinkLostError("x")))
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(_opens(1)[0], 0)
    client, _ = _client(_raising(AdminLinkNotSentError("x")))
    with pytest.raises(StoreWriteError):
        client.append_conditional(_opens(1)[0], 0)
    client, _ = _client(_raising(RuntimeError("x")))
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(_opens(1)[0], 0)


def test_a_duplicate_answer_carries_the_stored_record() -> None:
    entry = _opens(1)[0]
    client, link = _client(
        _answer(answer="APPEND_RESULT", status="DUPLICATE", head_seq=1,
                existing=entry.model_dump(mode="json"))
    )  # fmt: skip
    result = client.append_conditional(entry, 0)
    assert result.status is AppendStatus.DUPLICATE
    assert result.existing == entry
    assert result.head_seq == 1
    sent = json.loads(link.requests[0])
    assert sent == {
        "proto": PROTO,
        "op": "LEDGER_APPEND_CONDITIONAL",
        "entry": entry.model_dump(mode="json"),
        "expected_head_seq": 0,
        "idempotency_key": entry.idempotency_key,
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"answer": "APPEND_RESULT", "status": "DUPLICATE", "head_seq": 1, "existing": None},
        {"answer": "APPEND_RESULT", "status": "DUPLICATE", "head_seq": 1, "existing": {"seq": 1}},
        {"answer": "APPEND_RESULT", "status": "APPENDED", "head_seq": 1, "existing": {"seq": 1}},
        {"answer": "APPEND_RESULT", "status": "MAYBE", "head_seq": 1, "existing": None},
        {"answer": "APPEND_RESULT", "status": "APPENDED", "head_seq": True, "existing": None},
        {"answer": "APPEND_RESULT", "status": "APPENDED", "head_seq": 1},
        {"answer": "READ_RESULT", "entries": [], "complete": True},
        {"answer": "SURE"},
    ],
)
def test_a_malformed_append_answer_is_unknown(fields: dict[str, Any]) -> None:
    client, _ = _client(_answer(**fields))
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(_opens(1)[0], 0)


def test_an_answer_with_another_proto_is_not_trusted() -> None:
    bad = _enc({"proto": "other/v1", "answer": "APPEND_RESULT", "status": "APPENDED",
                "head_seq": 1, "existing": None})  # fmt: skip
    client, _ = _client(bad)
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(_opens(1)[0], 0)
    bad_read = _enc({"proto": "other/v1", "answer": "READ_RESULT", "entries": [], "complete": True})
    client, _ = _client(bad_read)
    with pytest.raises(StoreReadError):
        client.read(1)


def test_an_answer_of_another_kind_with_the_right_fields_is_not_used() -> None:
    # Added after the mutation run (C10 survived): the field set alone does not tell
    # the answer kinds apart when only the kind is wrong.
    entry = _opens(1)[0]
    append_shaped = _answer(answer="READ_RESULT", status="APPENDED", head_seq=1, existing=None)
    client, _ = _client(append_shaped)
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(entry, 0)
    read_shaped = _answer(answer="APPEND_RESULT", entries=[entry.model_dump(mode="json")],
                          complete=True)  # fmt: skip
    client, _ = _client(read_shaped)
    with pytest.raises(StoreReadError):
        client.read(1)


def test_an_answer_over_1_mib_is_not_used() -> None:
    entries = _opens(1)
    good = _answer(answer="READ_RESULT", entries=[entries[0].model_dump(mode="json")],
                   complete=True)  # fmt: skip
    padded = good + b" " * (admin_client.MAX_ANSWER_BYTES + 1 - len(good))
    client, _ = _client(padded)
    with pytest.raises(StoreReadError):
        client.read(1)
    ok_append = _answer(answer="APPEND_RESULT", status="APPENDED", head_seq=1, existing=None)
    client, _ = _client(ok_append + b" " * (admin_client.MAX_ANSWER_BYTES + 1 - len(ok_append)))
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(entries[0], 0)
    exact = ok_append + b" " * (admin_client.MAX_ANSWER_BYTES - len(ok_append))
    client, _ = _client(exact)
    assert client.append_conditional(entries[0], 0).status is AppendStatus.APPENDED


def _pages(*pages: tuple[list[SignedEntry], bool]) -> Callable[[bytes], bytes]:
    queue = list(pages)

    def fn(_: bytes) -> bytes:
        entries, complete = queue.pop(0)
        return _answer(answer="READ_RESULT", entries=[e.model_dump(mode="json") for e in entries],
                       complete=complete)  # fmt: skip

    return fn


def test_the_client_checks_that_the_read_records_follow_on() -> None:
    e = _opens(3)
    client, _ = _client(_pages(([e[0], e[2]], True)))
    with pytest.raises(StoreReadError):
        client.read(1)
    client, _ = _client(_pages(([e[1], e[2]], True)))
    with pytest.raises(StoreReadError):
        client.read(1)
    client, _ = _client(_pages(([e[0]], False), ([e[2]], True)))
    with pytest.raises(StoreReadError):
        client.read(1)
    client, link = _client(_pages(([e[0]], False), ([e[1], e[2]], True)))
    assert client.read(1) == tuple(e)
    assert [json.loads(r)["from_seq"] for r in link.requests] == [1, 2]


def test_an_incomplete_empty_page_is_a_read_error() -> None:
    client, _ = _client(_pages(([], False)))
    with pytest.raises(StoreReadError):
        client.read(1)


def test_the_client_stops_after_1024_pages() -> None:
    e = _opens(1)[0]
    calls = {"n": 0}

    def endless(request: bytes) -> bytes:
        calls["n"] += 1
        seq = json.loads(request)["from_seq"]
        page = e.model_copy(update={"seq": seq})
        return _answer(answer="READ_RESULT", entries=[page.model_dump(mode="json")],
                       complete=False)  # fmt: skip

    client, _ = _client(endless)
    with pytest.raises(StoreReadError):
        client.read(1)
    assert calls["n"] == 1024


@pytest.mark.parametrize(
    "answer",
    [
        _answer(answer="REFUSED", reason="RATE_LIMITED"),
        _answer(answer="OUTCOME_UNKNOWN", reason="INTERNAL"),
        _answer(answer="APPEND_RESULT", status="APPENDED", head_seq=1, existing=None),
        _answer(answer="READ_RESULT", entries=[{"seq": 1}], complete=True),
        _answer(answer="READ_RESULT", entries=[], complete="yes"),
        b"not json",
    ],
)
def test_read_answers_other_than_a_good_page_are_read_errors(answer: bytes) -> None:
    client, _ = _client(answer)
    with pytest.raises(StoreReadError):
        client.read(1)


@pytest.mark.parametrize("exc", [AdminLinkLostError("x"), AdminLinkNotSentError("x"), OSError()])
def test_link_failures_on_read_are_read_errors(exc: Exception) -> None:
    client, _ = _client(_raising(exc))
    with pytest.raises(StoreReadError):
        client.read(1)


# ------------------------------------------------------------------ technical gate (E 41)


def test_a_conditional_append_with_a_moved_head_is_retried_by_the_ledger() -> None:
    rig = Rig()
    _open(rig.ledger, 1)

    def other_writer(store: FakeSpendStore) -> None:
        other = SpendLedger(store=store, signer=_p1(), start=applied_restart())
        _open(other, 2)

    rig.store.append_faults.append(other_writer)
    got = _alloc(rig.ledger)
    assert got.seq == 3
    kinds = [e.body.kind for e in rig.store.entries]
    assert kinds == ["ENVELOPE_OPEN", "ENVELOPE_OPEN", "ALLOCATE"]
    appends = [a for a in rig.backend.calls if a[0] == "append"]
    assert appends[-2:] == [("append", 1), ("append", 2)]


def test_the_same_record_is_stored_once_and_a_duplicate_answer_is_verified() -> None:
    rig = Rig()
    _open(rig.ledger)

    def same_writer(store: FakeSpendStore) -> None:
        _alloc(SpendLedger(store=store, signer=_p1(), start=applied_restart()))

    rig.store.append_faults.append(same_writer)
    got = _alloc(rig.ledger)
    assert _alloc(rig.ledger) == got
    assert [e.body.kind for e in rig.store.entries] == ["ENVELOPE_OPEN", "ALLOCATE"]


def test_a_lost_answer_after_the_write_is_confirmed_by_reading_again() -> None:
    rig = Rig()
    _open(rig.ledger)
    rig.link.faults.extend([None, "lost_after"])  # type: ignore[list-item]
    got = _alloc(rig.ledger)
    assert rig.store.entries[-1] == got
    assert len(rig.store.entries) == 2


def test_after_an_unknown_outcome_with_nothing_stored_the_same_key_is_written_again() -> None:
    rig = Rig()
    _open(rig.ledger)
    rig.link.faults.extend([None, "lost_before"])  # type: ignore[list-item]
    got = _alloc(rig.ledger)
    assert [e.idempotency_key for e in rig.store.entries] == ["envelope:env-1", "alloc:alloc-1"]
    assert rig.store.entries[-1] == got


# ------------------------------------------------------------------ safety gate: no Run unconfirmed


def _p3_down(rig: Rig) -> None:
    rig.link.faults.extend(["not_sent"] * 20)


def _rate_used(rig: Rig) -> None:
    for _ in range(60):
        rig.service.handle(PeerCred(pid=1, uid=P1_UID, gid=1), _read_req(1))


def _stopped(rig: Rig) -> None:
    rig.stop.stopped = True


def _always_slow(rig: Rig) -> None:
    for _ in range(3):
        rig.backend.append_hooks.append(_slow_append(rig.clock, 11.0))


def _fail_read() -> None:
    raise BackendReadError("injected")


def _lost_then_unreadable(rig: Rig) -> None:
    rig.link.faults.extend([None, "lost_after"])  # type: ignore[list-item]
    rig.backend.read_hooks.extend([lambda: None] + [_fail_read] * 4)


def _nothing(rig: Rig) -> None:
    del rig


@pytest.mark.parametrize(
    ("p1_uid", "breakage"),
    [
        (P1_UID, _p3_down),
        (P1_UID, _rate_used),
        (P1_UID, _stopped),
        (P1_UID, _always_slow),
        (P1_UID, _lost_then_unreadable),
        (OTHER_UID, _nothing),
    ],
    ids=["p3-down", "rate-used", "stopped", "always-slow", "lost-then-unreadable", "wrong-peer"],
)
def test_a_run_does_not_start_when_its_allocation_cannot_be_confirmed(
    p1_uid: int, breakage: Callable[[Rig], None]
) -> None:
    rig = Rig(p1_uid=p1_uid)
    _open(
        SpendLedger(store=rig.store, signer=_p1(), start=LedgerStart.first())
    )  # set up without the channel
    breakage(rig)
    started: list[str] = []

    def start_run() -> None:
        _alloc(rig.ledger)  # E 34: the Run starts only after its ALLOCATE is confirmed
        started.append("run-1")

    with pytest.raises(SpendStoreError):
        start_run()
    assert started == []


def test_the_same_run_starts_when_the_channel_works() -> None:
    rig = Rig()
    _open(SpendLedger(store=rig.store, signer=_p1(), start=LedgerStart.first()))
    assert _alloc(rig.ledger).body.kind == "ALLOCATE"


# ------------------------------------------------------------------ safety gate: not from the agent


def _contract(contract_id: str) -> dict[str, Any]:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    for contract in data["tool"]["importlinter"]["contracts"]:
        if contract["id"] == contract_id:
            found: dict[str, Any] = contract
            return found
    raise AssertionError(f"no contract {contract_id}")


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(f'"{v}"' for v in values) + "]"


def _lint(config: Path, src: Path) -> subprocess.CompletedProcess[str]:
    lint = Path(sys.executable).parent / "lint-imports"
    return subprocess.run(
        [str(lint), "--config", str(config), "--no-cache"],
        cwd=config.parent,
        env={"PYTHONPATH": str(src), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def _agent_path_config(tmp_path: Path) -> Path:
    contract = _contract("ledger-admin-off-the-agent-path")
    config = tmp_path / "admin-contract.toml"
    config.write_text(
        "[tool.importlinter]\n"
        'root_packages = ["agent_core"]\n\n'
        "[[tool.importlinter.contracts]]\n"
        f'id = "{contract["id"]}"\n'
        'name = "G07 check"\n'
        'type = "forbidden"\n'
        f"source_modules = {_toml_list(contract['source_modules'])}\n"
        f"forbidden_modules = {_toml_list(contract['forbidden_modules'])}\n"
    )
    return config


def test_the_agent_path_contract_names_the_agent_tool_and_model_modules() -> None:
    contract = _contract("ledger-admin-off-the-agent-path")
    assert contract["type"] == "forbidden"
    assert contract["forbidden_modules"] == ["agent_core.spend.admin_client"]
    for module in (
        "agent_core.runtime.agent_loop",
        "agent_core.tool",
        "agent_core.ports.model",
        "agent_core.adapters.fake_model",
        "agent_core.adapters.replay_model",
        "agent_core.planning",
        "agent_core.context",
    ):
        assert module in contract["source_modules"]
    assert contract.get("allow_indirect_imports", False) is False


def test_the_agent_path_contract_holds_on_the_tree(tmp_path: Path) -> None:
    result = _lint(_agent_path_config(tmp_path), REPO_ROOT / "src")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 broken" in result.stdout


@pytest.mark.parametrize(
    ("target", "statement"),
    [
        ("tool/registry.py", "import agent_core.spend.admin_client"),
        ("runtime/agent_loop.py", "from agent_core.spend.admin_client import LedgerAdminStore"),
        ("adapters/fake_model.py", "from agent_core.spend import admin_client"),
    ],
)
def test_a_planted_admin_import_on_the_agent_path_breaks_the_contract(
    tmp_path: Path, target: str, statement: str
) -> None:
    src = tmp_path / "src"
    shutil.copytree(
        REPO_ROOT / "src" / "agent_core",
        src / "agent_core",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    path = src / "agent_core" / target
    path.write_text(path.read_text() + f"\n{statement}  # planted\n")
    result = _lint(_agent_path_config(tmp_path), src)
    assert result.returncode != 0
    assert "broken" in result.stdout


SEND_PATH = [
    "agent_core_egress.gate",
    "agent_core_egress.transport",
    "agent_core_egress.request",
    "agent_core_egress.check",
    "agent_core_egress.destination",
    "agent_core_egress.inspector",
]


def _egress_split_config(tmp_path: Path) -> Path:
    config = tmp_path / "egress-split.toml"
    config.write_text(
        "[tool.importlinter]\n"
        'root_packages = ["agent_core_egress"]\n\n'
        "[[tool.importlinter.contracts]]\n"
        'id = "send-path-cannot-build-admin-messages"\n'
        'name = "G07: the send path does not import the ledger admin channel"\n'
        'type = "forbidden"\n'
        f"source_modules = {_toml_list(SEND_PATH)}\n"
        'forbidden_modules = ["agent_core_egress.ledger_admin"]\n\n'
        "[[tool.importlinter.contracts]]\n"
        'id = "admin-channel-does-not-use-the-send-path"\n'
        'name = "G07: the ledger admin channel does not import the send path"\n'
        'type = "forbidden"\n'
        'source_modules = ["agent_core_egress.ledger_admin"]\n'
        f"forbidden_modules = {_toml_list(SEND_PATH)}\n"
    )
    return config


def test_the_send_path_and_the_admin_channel_are_apart_in_p3(tmp_path: Path) -> None:
    result = _lint(_egress_split_config(tmp_path), REPO_ROOT / "src")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 broken" in result.stdout


@pytest.mark.parametrize(
    ("target", "statement"),
    [
        ("gate.py", "from agent_core_egress import ledger_admin"),
        ("ledger_admin.py", "from agent_core_egress import transport"),
    ],
)
def test_a_planted_import_between_the_send_path_and_the_admin_channel_is_found(
    tmp_path: Path, target: str, statement: str
) -> None:
    src = tmp_path / "src"
    shutil.copytree(
        REPO_ROOT / "src" / "agent_core_egress",
        src / "agent_core_egress",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    path = src / "agent_core_egress" / target
    path.write_text(path.read_text() + f"\n{statement}  # planted\n")
    result = _lint(_egress_split_config(tmp_path), src)
    assert result.returncode != 0
    assert "broken" in result.stdout


def test_a_send_gate_message_is_not_an_admin_message() -> None:
    rig = Rig()
    send_like = _enc({"method": "POST", "path": "/v1/messages", "headers": {}, "body": "x"})
    assert _refusal(rig.ask(send_like)) == "BAD_REQUEST"
    assert rig.backend.calls == []


def test_the_new_files_use_no_socket() -> None:
    for rel in ("src/agent_core/spend/admin_client.py", "src/agent_core_egress/ledger_admin.py"):
        text = (REPO_ROOT / rel).read_text()
        assert "import socket" not in text
        assert "_socket" not in text


def test_the_stopped_list_is_the_safe_side_records() -> None:
    # G12 changed this expectation: USAGE_FLOOR is a fourth safe-side record. It only
    # raises a month's count, and a restore, which writes it, runs while stopped. The
    # two records that start something new (ALLOCATE, and G12's CALL_HOLD) stay out.
    # G13 changed it again: ALLOCATION_SEAL is a fifth, a restore's record too (it only
    # raises what an allocation counts and shuts it for new holds).
    # G15 changed it again: RESTORE_APPLIED is a sixth, the last record of a restore's
    # application (it moves no sum).
    # G20 changed it again: REVOCATION_RECORDED (a revocation only takes away) joined.
    # G21 changed it again: OUTCOME_UNKNOWN, a restore's record that moves no sum, joined
    # (the owner's RESTORE_RESUME stays out, as MONTH_RESUME).
    assert (
        frozenset(
            {
                "ENVELOPE_CLOSE",
                "CHARGE",
                "MONTH_STOP",
                "USAGE_FLOOR",
                "ALLOCATION_SEAL",
                "RESTORE_APPLIED",
                "REVOCATION_RECORDED",
                "OUTCOME_UNKNOWN",
            }
        )
        == ledger_admin.STOPPED_ALLOWED
    )
    assert EnvelopeClose(envelope_id="e").kind in ledger_admin.STOPPED_ALLOWED
    assert Allocate.model_fields["kind"].default not in ledger_admin.STOPPED_ALLOWED
    assert "CALL_HOLD" not in ledger_admin.STOPPED_ALLOWED
    assert {"CALL_HOLD", "USAGE_FLOOR"} <= ledger_admin.ENTRY_KINDS
