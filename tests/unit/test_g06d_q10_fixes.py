"""pre-3a G06d (Q10): the fixes the designer decided after the Q10 review.

1. The ledger read over the admin channel: P1 keeps the records it has read, even from
   a read that failed part way, and asks P3 only for what follows them. A large ledger
   keeps taking ALLOCATEs, and the ALLOCATEs of one hour match the count limits.
2. Unicode format characters (Cf and their kind) are removed before the inspection and
   from the request that is carried; a value still encoded after one decoding of each
   kind is refused.
3. JSON nesting has a depth limit, refused with a reason (no RecursionError).
4. P3 confirms the backend's APPENDED by reading the record back; the client and the
   G02 ledger check that APPENDED names the record's seq.
5. The agent-path import contract covers ``adapters.file_broker``.

Fakes only (the P3 decision over a fake backend, a real AF_UNIX socket pair per
exchange, fake stores and clocks). Cost: $0.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.chain import GENESIS_HASH, entry_hash, seal
from agent_core.spend.errors import SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.store import (
    AppendResult,
    AppendStatus,
    StoreOutcomeUnknownError,
    StoreReadError,
)
from agent_core.spend.types import Allocate, Charge, EnvelopeOpen, SignedEntry
from agent_core_egress import ledger_admin
from agent_core_egress import request as egress_request
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.ledger_admin import (
    BackendAppendResult,
    BackendReadError,
    LedgerAdminService,
    PeerCred,
)
from agent_core_egress.request import CanonicalRequest, build_http11, canonicalize, check_request
from pre3a_support.admin_fakes import CallableLink, FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.egress_fakes import FakeClock
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

REPO_ROOT = Path(__file__).resolve().parents[2]
P1_UID = os.getuid()
PROTO = "agent-core/v1/ledger-admin"
DEC = "2026-12"


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1")


# ================================================================== 1. the ledger read


class _Rig:
    """The G02 ledger over the admin channel: P3's decision, a fake backend, a real
    AF_UNIX socket pair per exchange."""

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
        self.client = LedgerAdminStore(self.link)
        # G16: the tests fill the store before this handle first reads it
        self.ledger = SpendLedger(store=self.client, signer=_p1(), start=applied_restart())

    @property
    def store(self) -> FakeSpendStore:
        return self.backend.store

    def ask(self, request: bytes) -> dict[str, Any]:
        peer = PeerCred(pid=4242, uid=P1_UID, gid=100)
        decoded: dict[str, Any] = json.loads(self.service.handle(peer, request))
        return decoded

    def reads_from(self) -> list[int]:
        return [n for op, n in self.backend.calls if op == "read"]

    def alloc(self, n: int) -> tuple[str, int]:
        """One ALLOCATE through the channel: its outcome and the requests it cost."""
        before = self.link.exchanges
        outcome: str
        try:
            outcome = self.ledger.allocate(
                alloc_id=f"alloc-{n}",
                run_plan_id=f"plan-{n}",
                run_id=f"run-{n}",
                env_id="env-1",
                month=DEC,
                amount_max=1,
            ).body.kind
        except SpendStoreError as exc:
            outcome = f"SpendStoreError({exc.reason})"
        return outcome, self.link.exchanges - before


def _fill(store: FakeSpendStore, records: int) -> list[SignedEntry]:
    """``records`` sealed straight into the store (as Q10 did): the envelope the
    ALLOCATEs use, one allocation, then zero CHARGEs on it. (CHARGEs keep the G02 fold
    linear; ENVELOPE_OPEN or ALLOCATE fillers make it quadratic, see the doc 8.)"""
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


def test_a_ledger_of_15105_records_keeps_taking_allocates() -> None:
    # Q10 2.1: 15,105 records were the first size that never passed again.
    rig = _Rig()
    _fill(rig.store, 15_105)
    # The first read loads the whole ledger: 60 pages of 256, then the append.
    assert rig.alloc(1) == ("ALLOCATE", 61)
    # The window's 60 reads are spent; the next hour every ALLOCATE costs one read
    # (the records after the held ones) and one append, whatever the ledger's size.
    assert rig.alloc(2) == ("SpendStoreError(UNAVAILABLE)", 1)
    rig.clock.advance(ledger_admin.RATE_WINDOW_S)
    assert [rig.alloc(n) for n in range(3, 8)] == [("ALLOCATE", 2)] * 5
    # The backend's reads of that hour (P1's reads and P3's reads back) start at P1's
    # mark: nothing is read again from the start. (G06e: P1's ledger reads on from its
    # mark, the mark's own record first; in G06d the client read after its records.)
    first_hour = 60 + 1  # 60 pages, then P3 reads back ALLOCATE 1
    assert rig.reads_from()[:first_hour] == [1 + 256 * k for k in range(60)] + [15_106]
    assert min(rig.reads_from()[first_hour:]) == 15_105


def test_a_ledger_longer_than_one_hours_reads_loads_over_two_hours() -> None:
    # 20,000 records are 79 pages: more than one window's 60 reads.
    rig = _Rig()
    _fill(rig.store, 20_000)
    assert rig.alloc(1) == ("SpendStoreError(UNAVAILABLE)", 61)  # the 61st read is refused
    assert rig.reads_from() == [1 + 256 * k for k in range(60)]
    rig.clock.advance(ledger_admin.RATE_WINDOW_S)
    # What came is kept (G06e: verified, as P1's mark): the next hour reads on from the
    # mark's record 15,360 (19 pages), then appends.
    assert rig.alloc(2) == ("ALLOCATE", 20)
    assert rig.reads_from()[60:] == [15_360 + 256 * k for k in range(19)] + [20_001]
    assert [rig.alloc(n) for n in range(3, 6)] == [("ALLOCATE", 2)] * 3


def test_the_allocates_of_one_hour_match_the_count_limits() -> None:
    assert ledger_admin.READ_RATE_LIMIT == ledger_admin.APPEND_RATE_LIMIT == 60
    rig = _Rig()
    SpendLedger(store=rig.store, signer=_p1(), start=LedgerStart.first()).open_envelope(
        envelope_id="env-1", env_id="env-1", month=DEC, amount=10**6, monthly_cap=10**6
    )
    outcomes = [rig.alloc(n) for n in range(1, 62)]
    assert outcomes[:60] == [("ALLOCATE", 2)] * 60
    assert outcomes[60] == ("SpendStoreError(UNAVAILABLE)", 1)
    rig.clock.advance(ledger_admin.RATE_WINDOW_S)
    assert rig.alloc(99) == ("ALLOCATE", 2)


def test_a_read_failing_part_way_goes_on_after_the_records_it_received() -> None:
    rig = _Rig()
    entries = _fill(rig.store, 700)  # pages from 1, 257, 513

    def fail() -> None:
        raise BackendReadError("injected")

    rig.backend.read_hooks.extend([lambda: None, lambda: None, fail])
    with pytest.raises(StoreReadError) as exc:
        rig.client.read(1)
    # G06e: the client gives what it received (``partial``) and keeps nothing; P1's
    # ledger verifies it and goes on from its mark (test_g06e_q12_fixes.py).
    assert exc.value.partial == tuple(entries[:512])
    assert rig.client.read(600) == tuple(entries[599:])
    assert rig.reads_from() == [1, 257, 513, 600]


def test_a_page_that_breaks_the_run_keeps_only_the_records_before_the_break() -> None:
    rig = _Rig()
    entries = _fill(rig.store, 10)
    raw = [e.model_dump(mode="json") for e in entries]
    rig.backend.read_hooks.append(lambda: [raw[0], raw[1], raw[3]])  # seq 3 is missing
    with pytest.raises(StoreReadError) as exc:
        rig.client.read(1)
    assert exc.value.partial == tuple(entries[:2])  # G06e: given, not kept
    assert rig.client.read(1) == tuple(entries)
    assert rig.reads_from() == [1, 1]


# ================================================================== 2. format characters

KEY = b"k" * 32
CANARY = "CANARY-7f3a91c2"
JSON = "application/json"
T0 = datetime(2026, 12, 1, tzinfo=UTC)

# Q10 1.4's twelve, and others of the kind (Cf, variation selectors, fillers).
FORMAT_CHARS = [
    "\u200e", "\u200f", "\u202e", "\u2066", "\u2061", "\u2062", "\u061c", "\u180b",
    "\u034f", "\ufe0f", "\U000e0020", "\u3164",
    "\u00ad", "\u200b", "\u2063", "\u180e", "\u115f", "\u1160", "\uffa0", "\ufe00",
    "\U000e0101", "\U000e0001",
]  # fmt: skip


def _dest(**kw: Any) -> Destination:
    base: dict[str, Any] = {
        "destination_id": "fake-model",
        "purpose": Purpose.MODEL,
        "deployment": Deployment.LOCAL,
        "scheme": "https",
        "host": "fake.local.test",
        "port": 8443,
        "allowed_methods": frozenset({"POST", "GET"}),
        "allowed_paths": ("/v1/messages", "/v1/files/*"),
        "allowed_headers": frozenset({"accept", "x-request-tag"}),
        "allowed_labels": frozenset({DataLabel.PUBLIC, DataLabel.INTERNAL}),
        "credential_header": "x-api-key",
        "data_policy": DataPolicy(
            status=PolicyStatus.VERIFIED,
            verified_at=T0,
            expires_at=T0 + timedelta(days=90),
            evidence_ref="doc://policy-review-1",
            reviewer="owner",
        ),
        "max_request_bytes": 1_000_000,
        "max_header_count": 8,
        "max_header_bytes": 4096,
        "max_query_bytes": 4096,
    }
    base.update(kw)
    return Destination(**base)


def _raw(**kw: Any) -> CanonicalRequest:
    """A CanonicalRequest made directly, without ``canonicalize``."""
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


def _ins() -> FinalEgressInspector:
    return FinalEgressInspector(canaries=(CANARY,), fingerprint_key=KEY, fingerprints=frozenset())


def _reason_of(req: CanonicalRequest) -> str | None:
    try:
        _ins().inspect(req)
    except EgressRefusedError as exc:
        return exc.reason
    return None


def _refusal(fn: Callable[[], object]) -> str:
    with pytest.raises(EgressRefusedError) as info:
        fn()
    return info.value.reason


def _post(body: bytes) -> CanonicalRequest:
    return canonicalize(_dest(), method="POST", path="/v1/messages", body=body, content_type=JSON)


@pytest.mark.parametrize("sep", FORMAT_CHARS, ids=[f"U+{ord(c):04X}" for c in FORMAT_CHARS])
def test_a_canary_split_by_a_format_character_is_found(sep: str) -> None:
    split = sep.join(CANARY)
    for ascii_only in (True, False):
        body = json.dumps({"t": split}, ensure_ascii=ascii_only).encode()
        req = _raw(method="POST", content_type=JSON, body=body)
        assert _reason_of(req) == "INSPECT:CANARY:body"
    assert _reason_of(_raw(query=(("q", split),))) == "INSPECT:CANARY:query"


@pytest.mark.parametrize("sep", FORMAT_CHARS, ids=[f"U+{ord(c):04X}" for c in FORMAT_CHARS])
def test_canonicalize_removes_format_characters_from_what_is_carried(sep: str) -> None:
    req = canonicalize(_dest(), method="GET", path="/v1/messages",
                       query=(("q", f"a{sep}b"), (f"k{sep}", "v")))  # fmt: skip
    assert req.query == (("q", "ab"), ("k", "v"))
    for ascii_only in (True, False):  # written as the character and as \\uXXXX
        body = json.dumps({"t": f"a{sep}b", f"k{sep}": [f"{sep}c"]}, ensure_ascii=ascii_only)
        carried = _post(body.encode())
        assert json.loads(carried.body) == {"t": "ab", "k": ["c"]}


def test_the_carried_request_is_the_checked_text() -> None:
    req = _post(json.dumps({"t": "\u200e".join(CANARY)}).encode())
    assert json.loads(req.body) == {"t": CANARY}
    assert _reason_of(req) == "INSPECT:CANARY:body"


def test_canonicalize_keeps_a_written_backslash_and_other_characters() -> None:
    text = '{"t":"a\\\\u0041b","u":"caf\\u00e9 \u65e5\u672c \U0001f600","v":1.50}'
    req = _post(text.encode())
    assert req.body == text.encode()  # nothing to remove: the bytes are left as they are
    assert json.loads(req.body)["t"] == "a\\u0041b"
    # G06e: a written "\u200e" is an encoded format character: refused, not carried.
    encoded = '{"t":"a\\\\u200eb"}'
    assert _refusal(partial(_post, encoded.encode())) == "FORMAT_CHAR_NOT_ALLOWED"


def test_a_request_still_holding_format_characters_is_refused() -> None:
    dest = _dest()
    with_query = _raw(query=(("q", "a\u200eb"),))
    with_body = _raw(method="POST", content_type=JSON, body=json.dumps({"t": "a\u2066b"}).encode())
    for req in (with_query, with_body):
        assert _refusal(partial(check_request, dest, req)) == "FORMAT_CHAR_NOT_ALLOWED"
        assert _refusal(partial(build_http11, dest, req, None)) == "FORMAT_CHAR_NOT_ALLOWED"


@pytest.mark.parametrize(
    "text",
    ["%2541", "&#37;41", "&amp;#65;", "\\u002541", "%25%34%31", "&amp;amp;"],
)
def test_a_value_still_encoded_after_one_decoding_is_refused(text: str) -> None:
    assert _reason_of(_post(json.dumps({"t": text}).encode())) == "INSPECT:DOUBLE_ENCODING:body"
    assert _reason_of(_raw(query=(("q", text),))) == "INSPECT:DOUBLE_ENCODING:query"
    req = canonicalize(_dest(), method="GET", path="/v1/messages",
                       headers=(("x-request-tag", text),))  # fmt: skip
    assert _reason_of(req) == "INSPECT:DOUBLE_ENCODING:header"


@pytest.mark.parametrize("text", ["%41 &#66;", "100%", "AT&T", "50%25 off", "a &amp; b", "plain"])
def test_one_level_of_encoding_and_plain_text_pass(text: str) -> None:
    assert _reason_of(_post(json.dumps({"t": text}).encode())) is None
    assert _reason_of(_raw(query=(("q", text),))) is None


def test_a_json_escape_is_not_counted_as_a_level_of_encoding() -> None:
    # The string is "%41": one level. The body's own \\u0025 is how JSON writes it.
    assert _reason_of(_post(b'{"t":"\\u002541"}')) is None


# ================================================================== 3. JSON depth


def _deep(n: int) -> bytes:
    return ("[" * n + "]" * n).encode()


def test_json_nesting_of_the_limit_passes_and_one_more_is_refused() -> None:
    limit = egress_request.MAX_JSON_DEPTH
    assert limit == 64
    assert _post(_deep(limit)).body == _deep(limit)
    assert _refusal(lambda: _post(_deep(limit + 1))) == "BODY_TOO_DEEP"
    objects = ('{"a":' * (limit + 1) + "1" + "}" * (limit + 1)).encode()
    assert _refusal(lambda: _post(objects)) == "BODY_TOO_DEEP"


@pytest.mark.parametrize("depth", [1_500, 100_000])
def test_q10s_deep_bodies_are_refused_with_a_reason(depth: int) -> None:
    small = _dest(max_request_bytes=4096)
    refused = _refusal(
        lambda: canonicalize(
            small, method="POST", path="/v1/messages", body=_deep(depth), content_type=JSON
        )
    )
    assert refused == "BODY_TOO_DEEP"


def test_the_inspector_refuses_a_deep_body_it_is_handed_directly() -> None:
    req = _raw(method="POST", content_type=JSON, body=_deep(1_500))
    assert _refusal(lambda: _ins().inspect(req)) == "BODY_TOO_DEEP"


def test_brackets_inside_strings_are_not_nesting() -> None:
    for value in ("[" * 200, '"' + "[" * 200, "a\\", "\\" + "{" * 100):
        body = json.dumps({"t": value, "u": [1]}).encode()
        assert json.loads(_post(body).body)["t"] == value
        assert _reason_of(_raw(method="POST", content_type=JSON, body=body)) is None


# ================================================================== 4. APPENDED


def _entry(seq: int = 1, envelope: str = "env-1") -> SignedEntry:
    body = EnvelopeOpen(envelope_id=envelope, env_id="e-1", month=DEC, amount=10, monthly_cap=100)
    return seal(seq=seq, prev_hash=GENESIS_HASH, body=body, signer=_p1())


def _append_req(entry: SignedEntry) -> bytes:
    return json.dumps(
        {
            "proto": PROTO,
            "op": "LEDGER_APPEND_CONDITIONAL",
            "entry": entry.model_dump(mode="json"),
            "expected_head_seq": entry.seq - 1,
            "idempotency_key": entry.idempotency_key,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def _unknown(reason: str) -> dict[str, Any]:
    return {"answer": "OUTCOME_UNKNOWN", "proto": PROTO, "reason": reason}


def test_p3_reads_the_appended_record_back() -> None:
    rig = _Rig()
    answer = rig.ask(_append_req(_entry()))
    got = (answer["answer"], answer["status"], answer["head_seq"])
    assert got == ("APPEND_RESULT", "APPENDED", 1)
    assert rig.backend.calls == [("append", 0), ("read", 1)]


def test_p3_does_not_relay_an_appended_the_backend_did_not_store() -> None:
    rig = _Rig()
    rig.backend.append_hooks.append(
        lambda: BackendAppendResult(status="APPENDED", head_seq=1, existing=None)
    )
    assert rig.ask(_append_req(_entry())) == _unknown("NOT_STORED")


def test_p3_does_not_relay_an_appended_that_names_another_seq() -> None:
    rig = _Rig()
    e = _entry()

    def stored_but_says_77() -> BackendAppendResult:
        rig.store.append_conditional(e, 0)
        return BackendAppendResult(status="APPENDED", head_seq=77, existing=None)

    rig.backend.append_hooks.append(stored_but_says_77)
    assert rig.ask(_append_req(e)) == _unknown("BAD_BACKEND_ANSWER")


def test_p3_does_not_relay_an_appended_when_another_record_is_there() -> None:
    rig = _Rig()

    def stored_another() -> BackendAppendResult:
        rig.store.append_conditional(_entry(envelope="env-other"), 0)
        return BackendAppendResult(status="APPENDED", head_seq=1, existing=None)

    rig.backend.append_hooks.append(stored_another)
    assert rig.ask(_append_req(_entry())) == _unknown("NOT_STORED")


def test_p3_does_not_relay_an_appended_it_could_not_read_back() -> None:
    rig = _Rig()

    def fail() -> None:
        raise BackendReadError("injected")

    rig.backend.read_hooks.append(fail)
    assert rig.ask(_append_req(_entry())) == _unknown("UNCONFIRMED")


def test_the_time_limit_counts_the_read_back() -> None:
    for seconds, expected in ((10.0, "APPEND_RESULT"), (10.001, "OUTCOME_UNKNOWN")):
        rig = _Rig()

        def slow_read(clock: FakeClock = rig.clock, s: float = seconds) -> None:
            clock.advance(s)

        rig.backend.read_hooks.append(slow_read)
        assert rig.ask(_append_req(_entry()))["answer"] == expected


def test_the_client_does_not_accept_an_appended_for_another_seq() -> None:
    answer = json.dumps(
        {
            "proto": PROTO,
            "answer": "APPEND_RESULT",
            "status": "APPENDED",
            "head_seq": 77,
            "existing": None,
        }
    ).encode()
    client = LedgerAdminStore(CallableLink(lambda _req: answer))
    with pytest.raises(StoreOutcomeUnknownError):
        client.append_conditional(_entry(), 0)
    right = answer.replace(b'"head_seq": 77', b'"head_seq": 1')
    ok = LedgerAdminStore(CallableLink(lambda _req: right)).append_conditional(_entry(), 0)
    assert (ok.status, ok.head_seq) == (AppendStatus.APPENDED, 1)


class _WrongHeadStore(FakeSpendStore):
    """Answers APPENDED with another head; stores the entry only when ``store`` is set."""

    def __init__(self, *, store: bool) -> None:
        super().__init__()
        self.keep = store

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        if self.keep:
            super().append_conditional(entry, expected_head_seq)
        return AppendResult(status=AppendStatus.APPENDED, head_seq=entry.seq + 5, existing=None)


def test_the_g02_ledger_does_not_trust_an_appended_for_another_seq() -> None:
    lying = SpendLedger(store=_WrongHeadStore(store=False), signer=_p1(), start=LedgerStart.first())
    with pytest.raises(SpendStoreError) as info:
        lying.open_envelope(envelope_id="e", env_id="e", month=DEC, amount=1, monthly_cap=1)
    assert info.value.reason == "NOT_CONFIRMED"
    store = _WrongHeadStore(store=True)
    ledger = SpendLedger(store=store, signer=_p1(), start=LedgerStart.first())
    opened = ledger.open_envelope(envelope_id="e", env_id="e", month=DEC, amount=1, monthly_cap=1)
    assert store.read(1) == (opened,)  # confirmed by reading it back


def test_q10s_lying_backend_does_not_start_a_run() -> None:
    rig = _Rig()
    SpendLedger(store=rig.store, signer=_p1(), start=LedgerStart.first()).open_envelope(
        envelope_id="env-1", env_id="env-1", month=DEC, amount=100, monthly_cap=100
    )
    for _ in range(10):
        rig.backend.append_hooks.append(
            lambda: BackendAppendResult(status="APPENDED", head_seq=77, existing=None)
        )
    assert rig.alloc(1)[0].startswith("SpendStoreError")
    assert [e.body.kind for e in rig.store.entries] == ["ENVELOPE_OPEN"]


# ================================================================== 5. the import contract


def _contract() -> dict[str, Any]:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    for contract in data["tool"]["importlinter"]["contracts"]:
        if contract["id"] == "ledger-admin-off-the-agent-path":
            found: dict[str, Any] = contract
            return found
    raise AssertionError("no contract")


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(f'"{v}"' for v in values) + "]"


def test_the_agent_path_contract_names_the_file_broker() -> None:
    assert "agent_core.adapters.file_broker" in _contract()["source_modules"]


def test_a_planted_admin_import_in_the_file_broker_breaks_the_contract(tmp_path: Path) -> None:
    contract = _contract()
    config = tmp_path / "admin-contract.toml"
    config.write_text(
        "[tool.importlinter]\n"
        'root_packages = ["agent_core"]\n\n'
        "[[tool.importlinter.contracts]]\n"
        f'id = "{contract["id"]}"\n'
        'name = "G06d check"\n'
        'type = "forbidden"\n'
        f"source_modules = {_toml_list(contract['source_modules'])}\n"
        f"forbidden_modules = {_toml_list(contract['forbidden_modules'])}\n"
    )
    src = tmp_path / "src"
    shutil.copytree(REPO_ROOT / "src" / "agent_core", src / "agent_core",
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    broker = src / "agent_core" / "adapters" / "file_broker.py"
    planted = "\nfrom agent_core.spend import admin_client  # planted\n"
    broker.write_text(broker.read_text() + planted)
    result = subprocess.run(
        [str(Path(sys.executable).parent / "lint-imports"), "--config", str(config), "--no-cache"],
        cwd=tmp_path,
        env={"PYTHONPATH": str(src), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode != 0, result.stdout
    assert "BROKEN" in result.stdout
