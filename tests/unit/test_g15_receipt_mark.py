"""G15: the Receipt carries P1's mark, and a ledger handle built after a restart gives no
new spending before the restore is applied.

G14 left one large duty with the caller: the PEP's door took any Receipt of the right
form, so whoever held the PEP's port could send without P1's stages. Here the send
entrance signs the Receipt (and only after its stages), and the door verifies the mark,
whom it is for and that its one-time number is new. The key is a test key made at run
time (``secrets``), handed to the signer and the verifier when they are built.

The second part is the Spend Ledger: a handle opened in a restart (G16: every handle is
told its start, a ``LedgerStart``; the helper's ``after_restart=True``) refuses
``ALLOCATE``, ``CALL_HOLD`` and ``HOLD_NEXT_MONTH`` until ``apply_restore`` ended with
its ``RESTORE_APPLIED`` record, also for a caller that goes around the entrance.
"""

from __future__ import annotations

import ast
import inspect
import itertools
import os
import secrets
import textwrap
from collections.abc import Callable, Mapping
from typing import Any

import pytest

from agent_core.runtime import send_entrance
from agent_core.runtime.restore_gate import first_start
from agent_core.runtime.send_entrance import (
    EntranceRefusedError,
    HmacReceiptSigner,
    SendEntrance,
)
from agent_core.safety.revocation import RevocationCause
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.errors import SpendConflictError, SpendRefusedError, SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.types import AppliedRestore, idempotency_key
from agent_core_egress import entry
from agent_core_egress.destination import DataLabel
from agent_core_egress.entry import HmacReceiptVerifier, PepEntrance
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import AttemptState, Dispatch, Receipt
from agent_core_egress.ledger_admin import LedgerAdminService
from agent_core_egress.request import SealedRequest, request_hash, seal
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.chain import (
    CANARY,
    DEC,
    DEST,
    LEDGER_ID,
    OTHER_DEST,
    PATH,
    RECEIPT_KEY_GEN,
    SEAL_KEY,
    SECRET,
    Backup,
    CallResult,
    Chain,
    action_digest,
    bare,
    body_of,
    owner_resumes_restore,
    owner_signer,
    p1_signer,
    witness_writer_for,
)
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart
from pre3a_support.witness_fakes import FakeWitness

BODY = body_of("the draft the owner read and approved")
SCOPE = f"egress:{DEST}"
ENV = "env-a"
WH = "sha256:" + "7" * 64
OTHER_WH = "sha256:" + "8" * 64
_NONCES = itertools.count(1)

# ---------------------------------------------------------------- helpers


def _running() -> Chain:
    """A started P1 with run-1 (plan of 100) under way, December open."""
    chain = Chain()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    return chain


def _history() -> tuple[Chain, Backup]:
    """Run 1 has one call answered (10); the backup; then a second call of 60."""
    chain = _running()
    one = body_of("one")
    chain.answer(chain.call("run-1", chain.owner_approves(one, max_cost=10), body=one), actual=10)
    backup = chain.backup()
    two = body_of("two")
    chain.answer(chain.call("run-1", chain.owner_approves(two, max_cost=60), body=two), actual=60)
    return chain, backup


def _kinds(chain: Chain) -> list[str]:
    return [entry_.body.kind for entry_ in chain.raw_store.entries]


def _sealed(chain: Chain, body: bytes = BODY, *, dest: str = DEST) -> SealedRequest:
    request = chain.build(body, PATH, dest)
    action = bare(action_digest(dest, request_hash(request, SEAL_KEY), 10))
    return seal(request, labels=frozenset({DataLabel.INTERNAL}), action_hash=action, key=SEAL_KEY)


def _fields(chain: Chain, name: str, sealed: SealedRequest, **change: object) -> dict[str, object]:
    """Every field of a Receipt for ``sealed`` at ``chain``'s PEP, well formed, as a
    caller that knows the form would fill them in. No mark."""
    fields: dict[str, object] = {
        "receipt_id": f"rcpt-{name}",
        "permit_id": f"permit-{name}",
        "attempt_id": f"att-{name}",
        "pep_instance_id": chain.p3.pep_instance_id,
        "revocation_gen": chain.p3.revocation_gen,
        "expires_mono": chain.mono.now() + 60.0,
        "approval_expires_mono": chain.mono.now() + 60.0,
        "request_hash": sealed.request_hash,
        "destination_id": sealed.request.destination_id,
        "hold_id": f"call-{name}",
        "approval_id": f"apv-{name}",
        "owner_epoch": chain.approval_epoch,
        "ledger_id": LEDGER_ID,
        "nonce": f"nonce-{next(_NONCES)}",
        "key_generation": RECEIPT_KEY_GEN,
    }
    fields.update(change)
    return fields


def _marked(chain: Chain, name: str, sealed: SealedRequest, **change: object) -> dict[str, object]:
    """The same with P1's mark, made with the chain's test signer outside the entrance."""
    return chain.marked_receipt(**_fields(chain, name, sealed, **change))


def _not_sent(chain: Chain, attempt: Dispatch, reason: str) -> None:
    assert (attempt.state, attempt.reason, attempt.refused_at) == (
        AttemptState.ABORTED_BEFORE_DISPATCH,
        reason,
        "EGRESS",
    )
    assert attempt.nothing_sent
    assert chain.p3.transport.events == []
    assert chain.p3.transport.connections == []


def _reason(call: Callable[[], object]) -> str:
    with pytest.raises((SpendRefusedError, EntranceRefusedError)) as exc:
        call()
    error = exc.value
    assert isinstance(error, (SpendRefusedError, EntranceRefusedError))
    return str(error.reason)


def _pending(ledger: SpendLedger) -> bool:
    return ledger.restore_pending


# ---------------------------------------------------------------- 1. the bytes of the mark


def _sample() -> dict[str, object]:
    return {
        "receipt_id": "rcpt-1",
        "permit_id": "permit-1",
        "attempt_id": "att-1",
        "pep_instance_id": "pep-1",
        "revocation_gen": 9,
        "expires_mono": 60.5,
        "approval_expires_mono": 600.0,
        "request_hash": "ab" * 32,
        "destination_id": "dest-1",
        "hold_id": "call-w0-1",
        "approval_id": "apv-1",
        "owner_epoch": 5,
        "ledger_id": "ledger-1",
        "nonce": "0f" * 16,
        "key_generation": 1,
    }


def test_p1_and_the_gateway_agree_on_the_bytes_the_mark_covers() -> None:
    """The two packages do not import each other: each has its own copy of the table
    and of the byte form. They are the same, and the form is this one."""
    assert send_entrance.RECEIPT_FIELDS == entry.RECEIPT_FIELDS
    names = [name for name, _ in entry.RECEIPT_FIELDS]
    # what the instruction names, and every field the gate reads
    for bound in (
        "request_hash",
        "destination_id",
        "hold_id",
        "approval_id",
        "owner_epoch",
        "pep_instance_id",
        "revocation_gen",
        "ledger_id",
        "nonce",
    ):
        assert bound in names
    assert set(Receipt.model_fields) <= set(names)
    sample = _sample()
    expected = (
        b"agent-core/send-receipt/v1\n"
        b"receipt_id=s:rcpt-1\n"
        b"permit_id=s:permit-1\n"
        b"attempt_id=s:att-1\n"
        b"pep_instance_id=s:pep-1\n"
        b"revocation_gen=i:9\n"
        b"expires_mono=f:0x1.e400000000000p+5\n"
        b"approval_expires_mono=f:0x1.2c00000000000p+9\n"
        b"request_hash=s:" + b"ab" * 32 + b"\n"
        b"destination_id=s:dest-1\n"
        b"hold_id=s:call-w0-1\n"
        b"approval_id=s:apv-1\n"
        b"owner_epoch=i:5\n"
        b"ledger_id=s:ledger-1\n"
        b"nonce=s:" + b"0f" * 16 + b"\n"
        b"key_generation=i:1\n"
    )
    assert send_entrance.receipt_message(sample) == expected
    assert entry.receipt_message(sample) == expected
    # every field moves the bytes
    for name, kind in entry.RECEIPT_FIELDS:
        other = dict(sample)
        other[name] = {str: "zz", int: 77, float: 1.25}[kind]
        assert entry.receipt_message(other) != expected
        assert send_entrance.receipt_message(other) == entry.receipt_message(other)


class _Text(str):
    __slots__ = ()


@pytest.mark.parametrize("message", [send_entrance.receipt_message, entry.receipt_message])
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("receipt_id", ""),
        ("receipt_id", "a\nreceipt_id=s:b"),  # a line inside a value
        ("receipt_id", "a" + chr(0x2028) + "b"),
        ("receipt_id", "x" * 201),
        ("receipt_id", _Text("rcpt-1")),
        ("receipt_id", b"rcpt-1"),
        ("revocation_gen", True),
        ("revocation_gen", -1),
        ("revocation_gen", 9.0),
        ("owner_epoch", "5"),
        ("expires_mono", 60),
        ("expires_mono", float("nan")),
        ("approval_expires_mono", float("inf")),
        ("nonce", None),
    ],
)
def test_the_bytes_are_made_of_exact_forms_only(
    message: Callable[[Mapping[str, object]], bytes], name: str, value: object
) -> None:
    fields = _sample()
    fields[name] = value
    with pytest.raises(ValueError, match=r"^BAD_RECEIPT$"):
        message(fields)


@pytest.mark.parametrize("message", [send_entrance.receipt_message, entry.receipt_message])
def test_the_bytes_are_of_exactly_the_fields(
    message: Callable[[Mapping[str, object]], bytes],
) -> None:
    less = _sample()
    del less["nonce"]
    more = {**_sample(), "mac": "00"}
    for fields in (less, more, {}):
        with pytest.raises(ValueError, match=r"^BAD_RECEIPT$"):
            message(fields)


def test_the_test_signer_and_verifier_keep_their_key_to_themselves() -> None:
    key = secrets.token_bytes(32)
    signer = HmacReceiptSigner(key, key_generation=3)
    verifier = HmacReceiptVerifier(key, key_generation=3)
    assert (signer.key_generation, verifier.key_generation) == (3, 3)
    message = send_entrance.receipt_message(_sample())
    mac = signer.sign(message)
    assert len(mac) == 64
    assert verifier.verify(message, mac)
    # another key, another message, another form
    assert not HmacReceiptVerifier(secrets.token_bytes(32), key_generation=3).verify(message, mac)
    assert not verifier.verify(message + b"x", mac)
    assert not verifier.verify(message, mac[:-1] + ("0" if mac[-1] != "0" else "1"))
    assert not verifier.verify(message, "")
    assert not verifier.verify(message, mac.encode())  # type: ignore[arg-type]
    assert not verifier.verify(message.decode(), mac)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        signer.sign("text")  # type: ignore[arg-type]
    # the Gateway's half cannot be asked to sign, and neither half shows its key
    assert not hasattr(verifier, "sign")
    for part in (signer, verifier):
        assert key.hex() not in repr(part)
        assert "key_generation=3" in repr(part)
        assert not hasattr(part, "__dict__")
        assert [name for name in dir(part) if not name.startswith("_")] == [
            "key_generation",
            "sign" if part is signer else "verify",
        ]
    # a short key or a generation that is not a number is not taken
    for make in (HmacReceiptSigner, HmacReceiptVerifier):
        for bad in (b"short", key[:31], key.hex(), None):
            with pytest.raises(ValueError, match="RECEIPT_KEY_TOO_SHORT"):
                make(bad, key_generation=1)  # type: ignore[arg-type]
        for generation in (-1, True, "1", None):
            with pytest.raises(ValueError, match="BAD_KEY_GENERATION"):
                make(key, key_generation=generation)  # type: ignore[arg-type]


# ---------------------------------------------------------------- 2. P1 signs, and only last


def test_the_receipt_p1_hands_over_carries_the_mark_and_what_it_binds() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert result.sent
    (receipt,) = chain.p3.receipts
    assert set(receipt) == {name for name, _ in entry.RECEIPT_FIELDS} | {"mac"}
    assert all(type(value) in (str, int, float) for value in receipt.values())
    assert receipt["hold_id"] == result.call_id == "call-w0-1"
    assert receipt["approval_id"] == approved.approval_id
    assert receipt["owner_epoch"] == chain.approval_epoch
    assert receipt["ledger_id"] == LEDGER_ID == chain.ledger.ledger_id
    assert receipt["pep_instance_id"] == chain.p3.pep_instance_id
    assert receipt["revocation_gen"] == chain.p3.revocation_gen
    assert receipt["destination_id"] == DEST
    assert receipt["request_hash"] == _sealed(chain).request_hash
    assert receipt["key_generation"] == RECEIPT_KEY_GEN
    assert receipt["receipt_id"] == result.receipt_id
    nonce = receipt["nonce"]
    assert isinstance(nonce, str)
    assert len(nonce) == 32
    assert int(nonce, 16) >= 0
    # the mark is over exactly these fields, under the key the entrance was given
    fields = {name: value for name, value in receipt.items() if name != "mac"}
    verifier = HmacReceiptVerifier(chain.durable.receipt_key, key_generation=RECEIPT_KEY_GEN)
    assert verifier.verify(entry.receipt_message(fields), str(receipt["mac"]))
    # the next call has another number and another mark
    other = body_of("a second text")
    chain.call("run-1", chain.owner_approves(other, max_cost=10), body=other)
    second = chain.p3.receipts[1]
    assert second["nonce"] != nonce
    assert second["mac"] != receipt["mac"]
    assert second["hold_id"] == "call-w0-2"


def _spy_on_the_signer(monkeypatch: pytest.MonkeyPatch, chain: Chain) -> list[bytes]:
    signed: list[bytes] = []
    real = chain.receipt_signer

    class Spy:
        key_generation = real.key_generation

        def sign(self, message: bytes) -> str:
            signed.append(message)
            return real.sign(message)

    assert chain.entrance is not None
    monkeypatch.setattr(chain.entrance, "_receipt_signer", Spy())
    return signed


def test_no_receipt_is_signed_for_a_call_that_stops_before_the_permit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The mark says: the hold stands, the approval is the owner's and its use is
    counted, the SAG and the PEP's EgressCheck passed. A call that stops anywhere
    before that gets no mark, so nothing a PEP would send exists for it."""
    chain = _running()
    signed = _spy_on_the_signer(monkeypatch, chain)
    approved = chain.owner_approves(BODY, max_cost=40)
    secret = body_of("the key is " + SECRET)
    other = body_of("not what the owner read")
    stops: list[tuple[str, Callable[[], CallResult]]] = [
        ("BINDING", lambda: chain.call("run-9", approved, body=BODY)),
        ("BUILD", lambda: chain.call("run-1", approved, body=BODY, path="/v2/other")),
        ("SAG", lambda: chain.call("run-1", approved, body=secret)),
        ("APPROVAL", lambda: chain.call("run-1", approved, body=other)),
        ("HOLD", lambda: chain.call("run-1", chain.owner_approves(BODY, max_cost=101), body=BODY)),
    ]
    for stage, call in stops:
        assert call().stage == stage
    # EGRESS: the Gateway has a newer access epoch
    chain.p3.entrance.raise_access_epoch(7)
    assert chain.call("run-1", approved, body=BODY).stage == "EGRESS"
    # PERMIT: an open revocation of the scope; APPROVAL at the permit step: withdrawn
    late = _running()
    late_signed = _spy_on_the_signer(monkeypatch, late)
    late.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    assert late.call("run-1", late.owner_approves(BODY, max_cost=40), body=BODY).stage == "PERMIT"
    taken = _running()
    taken_signed = _spy_on_the_signer(monkeypatch, taken)
    monkeypatch.setattr(taken.uses, "claim", lambda approval_id, max_uses: False)
    used = taken.call("run-1", taken.owner_approves(BODY, max_cost=40), body=BODY)
    assert (used.stage, used.reason) == ("APPROVAL", "USED")
    assert signed == late_signed == taken_signed == []
    assert chain.p3.receipts == late.p3.receipts == taken.p3.receipts == []
    # and the call that passes all of it is signed once
    fine = _running()
    fine_signed = _spy_on_the_signer(monkeypatch, fine)
    assert fine.call("run-1", fine.owner_approves(BODY, max_cost=40), body=BODY).sent
    assert len(fine_signed) == 1
    assert fine_signed[0].startswith(b"agent-core/send-receipt/v1\n")


def test_the_signer_is_used_in_the_permit_step_and_nowhere_else() -> None:
    """Read from the source: one use of the signer's ``sign``, in ``_permit``, after the
    revocation check, the approval's second check and the count of its use."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(SendEntrance)))
    uses: list[str] = []
    for method in ast.walk(tree):
        if not isinstance(method, ast.FunctionDef):
            continue
        for node in ast.walk(method):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "sign"
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "_receipt_signer"
            ):
                uses.append(method.name)
    assert uses == ["_permit"]
    permit = inspect.getsource(SendEntrance._permit)
    order = [
        permit.index("check_issue("),
        permit.index("self._approval_refusal("),
        permit.index("self._uses.claim("),
        permit.index("self._receipt_signer.sign("),
    ]
    assert order == sorted(order)
    # and the permit step is reached from one place, after the EgressCheck and the record
    call = inspect.getsource(SendEntrance.call)
    assert call.count("self._permit(") == 1
    assert (
        call.index("ready.pep.check(") < call.index("self._permit(") < call.index("ready.pep.send(")
    )
    assert "_permit(" not in inspect.getsource(SendEntrance._to_the_hold)


def _open(chain: Chain, start: object, **change: object) -> SendEntrance:
    assert chain.entrance is not None
    parts: dict[str, Any] = {
        "ledger": chain.ledger,
        "bindings": chain.book,
        "call_gate": chain.call_gate,
        "revocations": chain.revocations,
        "uses": chain.uses,
        "approval_key": chain.owner_channel._key,
        "tenant_id": "t",
        "max_approval_ttl_ms": 1,
        "owner_epoch": 1,
        "access_epoch": 1,
        "sealer": chain.sealer,
        "sag": chain.entrance._sag,
        "records": chain.records,
        "wall": chain.wall,
        "mono": chain.mono,
        "call_seconds": 60.0,
        "receipt_signer": chain.receipt_signer,
    }
    parts.update(change)
    # G20: the entrance writes to the witness itself (a writer of its own here)
    if isinstance(parts["ledger"], SpendLedger):
        parts.setdefault("witness", witness_writer_for(parts["ledger"]))
    parts.setdefault("worker_gen", 0)
    return SendEntrance(start=start, **parts)  # type: ignore[arg-type]


class _OnlyGeneration:
    key_generation = 1


class _OnlySign:
    def sign(self, message: bytes) -> str:
        return "00"

    def verify(self, message: bytes, mac: str) -> bool:
        return True


class _BoolGeneration(_OnlySign):
    key_generation = True


def test_an_entrance_opens_only_with_a_signer_and_a_named_ledger() -> None:
    settings = Chain()
    for bad in (
        None,
        object(),
        b"key",
        settings.durable.receipt_key,
        _OnlyGeneration(),
        _OnlySign(),
        _BoolGeneration(),
    ):
        with pytest.raises(TypeError, match="ReceiptSigner"):
            _open(
                settings,
                first_start(witness=FakeWitness(), seen_head=None),
                ledger=SpendLedger(
                    store=FakeSpendStore(),
                    signer=p1_signer(),
                    ledger_id="ledger-x",
                    start=LedgerStart.first(),
                ),
                receipt_signer=bad,
            )
    nameless = SpendLedger(store=FakeSpendStore(), signer=p1_signer(), start=LedgerStart.first())
    assert (
        _reason(
            lambda: _open(
                settings, first_start(witness=FakeWitness(), seen_head=None), ledger=nameless
            )
        )
        == "LEDGER_ID_REQUIRED"
    )


# ---------------------------------------------------------------- 3. a caller with the PEP's port


def test_a_receipt_of_the_right_form_without_p1s_mark_is_not_sent() -> None:
    """The instruction's scene: a caller that holds the PEP's port, knows the form, has
    the door check its own request and presents a Receipt it filled in itself."""
    chain = _running()
    sealed = _sealed(chain)
    real = chain.call("run-1", chain.owner_approves(body_of("x"), max_cost=10), body=body_of("x"))
    assert real.sent
    sent_before = len(chain.p3.transport.connections)
    entries_before = list(chain.raw_store.entries)
    stolen = str(chain.p3.receipts[-1]["mac"])  # the mark of another call
    other_key = HmacReceiptSigner(secrets.token_bytes(32), key_generation=RECEIPT_KEY_GEN)
    full = _fields(chain, "f", sealed)
    gate_form = Receipt(**{name: full[name] for name in Receipt.model_fields})  # type: ignore[arg-type]
    tries: list[tuple[str, object, str]] = [
        ("the gate's form, as fields", gate_form.model_dump(), "BAD_RECEIPT"),
        ("the gate's own type", gate_form, "BAD_RECEIPT"),
        ("every field, no mark", _fields(chain, "a", sealed), "RECEIPT_NOT_AUTHENTIC"),
        ("an empty mark", {**_fields(chain, "b", sealed), "mac": ""}, "RECEIPT_NOT_AUTHENTIC"),
        (
            "a mark of zeros",
            {**_fields(chain, "c", sealed), "mac": "0" * 64},
            "RECEIPT_NOT_AUTHENTIC",
        ),
        (
            "a mark that is not text",
            {**_fields(chain, "d", sealed), "mac": 7},
            "RECEIPT_NOT_AUTHENTIC",
        ),
        (
            "another call's mark",
            {**_fields(chain, "e", sealed), "mac": stolen},
            "RECEIPT_NOT_AUTHENTIC",
        ),
        (
            "signed with another key",
            {
                **_fields(chain, "g", sealed),
                "mac": other_key.sign(entry.receipt_message(_fields(chain, "g", sealed))),
            },
            "RECEIPT_NOT_AUTHENTIC",
        ),
        ("one field more", {**_marked(chain, "h", sealed), "extra": 1}, "BAD_RECEIPT"),
        ("not a mapping", "rcpt-1", "BAD_RECEIPT"),
        ("nothing", None, "BAD_RECEIPT"),
    ]
    for label, receipt, reason in tries:
        attempt = chain.p3.push(receipt, sealed)  # type: ignore[arg-type]
        assert (attempt.state, attempt.reason, attempt.refused_at) == (
            AttemptState.ABORTED_BEFORE_DISPATCH,
            reason,
            "EGRESS",
        ), label
        assert attempt.nothing_sent, label
    assert len(chain.p3.transport.connections) == sent_before
    assert chain.raw_store.entries == entries_before
    # (the "signed with another key" try signs other field values than it presents only
    # in its one-time number; the same fields under another key:)
    same = _fields(chain, "i", sealed)
    wrong = {**same, "mac": other_key.sign(entry.receipt_message(same))}
    assert chain.p3.push(wrong, sealed).reason == "RECEIPT_NOT_AUTHENTIC"
    # with P1's key the same fields pass the door: it is the mark that was missing
    assert chain.p3.push(chain.marked_receipt(**same), sealed).written


_CHANGED: dict[str, object] = {
    "receipt_id": "rcpt-other",
    "permit_id": "permit-other",
    "attempt_id": "att-other",
    "pep_instance_id": "pep-99",
    "revocation_gen": 10_000,
    "expires_mono": 1.0e9,
    "approval_expires_mono": 1.0e9,
    "request_hash": "cd" * 32,
    "destination_id": OTHER_DEST,
    "hold_id": "call-of-another",
    "approval_id": "apv-of-another",
    "owner_epoch": 99,
    "ledger_id": "ledger-other",
    "nonce": "nonce-other",
}


@pytest.mark.parametrize("name", sorted(_CHANGED))
def test_a_field_changed_after_the_mark_was_made_is_not_sent(name: str) -> None:
    """A real mark with one field rewritten (the destination, the hash, the hold, the
    approval, an end, a generation ...): the mark is over every field."""
    chain = _running()
    sealed = _sealed(chain)
    receipt = _marked(chain, "t", sealed)
    assert receipt[name] != _CHANGED[name]
    receipt[name] = _CHANGED[name]
    _not_sent(chain, chain.p3.push(receipt, sealed), "RECEIPT_NOT_AUTHENTIC")
    # the request the caller would rather send does not help it either
    if name == "request_hash":
        other = _sealed(chain, body_of("what the caller wants out"))
        receipt[name] = other.request_hash
        _not_sent(chain, chain.p3.push(receipt, other), "RECEIPT_NOT_AUTHENTIC")
    if name == "destination_id":
        other = _sealed(chain, dest=OTHER_DEST)
        _not_sent(chain, chain.p3.push(receipt, other), "RECEIPT_NOT_AUTHENTIC")


def test_a_receipt_of_another_key_generation_is_not_looked_at_further() -> None:
    chain = _running()
    sealed = _sealed(chain)
    # the same key under another number: the door answers before it verifies
    next_gen = HmacReceiptSigner(chain.durable.receipt_key, key_generation=RECEIPT_KEY_GEN + 1)
    fields = _fields(chain, "k", sealed, key_generation=RECEIPT_KEY_GEN + 1)
    receipt = {**fields, "mac": next_gen.sign(entry.receipt_message(fields))}
    _not_sent(chain, chain.p3.push(receipt, sealed), "RECEIPT_KEY_GENERATION")
    # the number rewritten on a real mark
    rewritten = _marked(chain, "l", sealed)
    rewritten["key_generation"] = RECEIPT_KEY_GEN + 1
    _not_sent(chain, chain.p3.push(rewritten, sealed), "RECEIPT_KEY_GENERATION")


def test_a_receipt_is_for_one_pep_one_ledger_and_not_for_an_older_owner_epoch() -> None:
    chain = _running()
    sealed = _sealed(chain)
    door = chain.p3.entrance
    assert door.owner_epoch == chain.approval_epoch == 5
    for label, change, reason in (
        ("another PEP", {"pep_instance_id": "pep-2"}, "RECEIPT_OTHER_PEP"),
        ("another ledger", {"ledger_id": "ledger-other"}, "RECEIPT_OTHER_LEDGER"),
        ("an older owner epoch", {"owner_epoch": 4}, "RECEIPT_STALE_EPOCH"),
    ):
        receipt = _marked(chain, label[:3], sealed, **change)  # signed for it by P1's key
        _not_sent(chain, chain.p3.push(receipt, sealed), reason)
    # an older revocation generation is the gate's refusal, as before G15
    old_gen = _marked(chain, "gen", sealed, revocation_gen=chain.p3.revocation_gen - 1)
    stale = chain.p3.push(old_gen, sealed)
    assert (stale.reason, stale.refused_at, stale.nothing_sent) == ("REVOKED_GEN", "GATE", True)
    assert chain.p3.transport.connections == []
    # the owner epoch moves on at the door: what was good is stale; it does not go back
    door.raise_owner_epoch(6)
    assert door.owner_epoch == 6
    was_good = _marked(chain, "was", sealed)
    _not_sent(chain, chain.p3.push(was_good, sealed), "RECEIPT_STALE_EPOCH")
    for back in (5, True, "7", None):
        with pytest.raises(EgressRefusedError, match="OWNER_EPOCH_BACKWARDS"):
            door.raise_owner_epoch(back)  # type: ignore[arg-type]
    assert door.owner_epoch == 6
    door.raise_owner_epoch(6)  # the same again is not a step back
    assert chain.p3.push(_marked(chain, "now", sealed, owner_epoch=6), sealed).written


def test_a_one_time_number_is_spent_by_the_first_real_presentation() -> None:
    chain = _running()
    sealed = _sealed(chain)
    door = chain.p3.entrance
    door.grant_lease(3.0)
    # 1. presented with no usable check: refused -- and gone. P1 gives the hold of such
    #    a call back, so the Receipt must not be good later.
    receipt = _marked(chain, "one", sealed, nonce="number-1")
    _not_sent(chain, door.send(receipt, object(), sealed), "NOT_CHECKED")
    _not_sent(chain, chain.p3.push(receipt, sealed), "RECEIPT_REPLAYED")
    # 2. the same number under another Receipt id, signed again: still spent
    again = _marked(chain, "two", sealed, nonce="number-1")
    _not_sent(chain, chain.p3.push(again, sealed), "RECEIPT_REPLAYED")
    # 3. a presentation that is not authentic spends nothing: nobody can burn P1's
    #    numbers without its key
    forged = {**_fields(chain, "three", sealed, nonce="number-2"), "mac": "0" * 64}
    _not_sent(chain, chain.p3.push(forged, sealed), "RECEIPT_NOT_AUTHENTIC")
    for change, reason in (
        ({"pep_instance_id": "pep-2"}, "RECEIPT_OTHER_PEP"),
        ({"ledger_id": "x"}, "RECEIPT_OTHER_LEDGER"),
        ({"owner_epoch": 4}, "RECEIPT_STALE_EPOCH"),
    ):
        elsewhere = _marked(chain, "four", sealed, nonce="number-2", **change)
        assert chain.p3.push(elsewhere, sealed).reason == reason
    real = _marked(chain, "five", sealed, nonce="number-2")
    assert chain.p3.push(real, sealed).written
    # 4. and after it was sent
    _dispatch = chain.p3.push(real, sealed)
    assert (_dispatch.reason, _dispatch.nothing_sent) == ("RECEIPT_REPLAYED", True)
    assert len(chain.p3.transport.connections) == 1


def test_the_receipt_p1_made_is_good_for_its_own_send_only() -> None:
    """Through the entrance: the Receipt of a sent call, and of a call the Gateway
    refused after the mark was made, cannot be brought to the door again."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    assert chain.call("run-1", approved, body=BODY).sent
    replay = chain.p3.push(chain.p3.receipts[0], _sealed(chain))
    assert (replay.reason, replay.nothing_sent) == ("RECEIPT_REPLAYED", True)
    # a call whose send the door refuses (the access epoch moved between check and send)
    real_check = chain.p3.check

    def check_then_move(*args: Any, **kwargs: Any) -> Any:
        answer = real_check(*args, **kwargs)
        chain.p3.entrance.raise_access_epoch(7)
        return answer

    chain.p3.check = check_then_move  # type: ignore[method-assign]
    other = body_of("another text")
    refused = chain.call("run-1", chain.owner_approves(other, max_cost=10), body=other)
    assert (refused.stage, refused.reason) == ("EGRESS", "STALE_ACCESS_EPOCH")
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert view.pending_unknown == 40  # only the first call's hold: this one went back
    # P1 gave the hold back; the marked Receipt of that call exists. It is dead.
    dead = chain.p3.receipts[1]
    late = chain.p3.push(dead, _sealed(chain, other))
    assert (late.reason, late.nothing_sent) == ("RECEIPT_REPLAYED", True)
    assert len(chain.p3.transport.connections) == 1


def test_an_entrance_and_a_pep_with_different_keys_send_nothing() -> None:
    """The wiring gave the PEP another key than P1's: the call ends at the door, the
    hold goes back. (The approval's use was counted at the permit step and stays.)"""
    chain = Chain(with_pep=False)
    chain.durable.receipt_key = secrets.token_bytes(32)  # the PEP's verifier gets this one
    chain.start_pep()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("EGRESS", "RECEIPT_NOT_AUTHENTIC")
    assert chain.p3.transport.connections == []
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown) == (0, 0)
    assert _kinds(chain)[-2:] == ["CALL_HOLD", "CHARGE"]
    assert chain.exact_uses == {approved.approval_id: 1}


def test_the_door_is_built_with_a_verifier_a_ledger_and_an_owner_epoch() -> None:
    chain = _running()
    verifier = HmacReceiptVerifier(secrets.token_bytes(32), key_generation=1)

    def build(**change: object) -> PepEntrance:
        parts: dict[str, Any] = {
            "pep_instance_id": "pep-x",
            "revocation_gen": 1,
            "access_epoch": 6,
            "clock": chain.mono,
            "wall": chain.wall.now,
            "transport": FakeTransport(),
            "margin": 0.5,
            "instances": FakePepInstances(),
            "registry": chain.registry,
            "key": SEAL_KEY,
            "inspector": chain.p3.inspector,
            "credentials": lambda destination_id: None,
            "receipt_verifier": verifier,
            "ledger_id": LEDGER_ID,
            "owner_epoch": 5,
        }
        parts.update(change)
        return PepEntrance(**parts)

    assert build().owner_epoch == 5
    for bad in (
        None,
        object(),
        b"key",
        HmacReceiptSigner(secrets.token_bytes(32), key_generation=1),
        _OnlyGeneration(),
        _OnlySign(),
        _BoolGeneration(),
    ):
        with pytest.raises(TypeError, match="ReceiptVerifier"):
            build(receipt_verifier=bad)
    for bad_id in ("", None, 7):
        with pytest.raises(ValueError, match="BAD_LEDGER_ID"):
            build(ledger_id=bad_id)
    for bad_epoch in (-1, True, "5", None):
        with pytest.raises(ValueError, match="BAD_OWNER_EPOCH"):
            build(owner_epoch=bad_epoch)
    # the epoch is a number also when it is raised (True is not 1 here)
    zero = build(owner_epoch=0)
    with pytest.raises(EgressRefusedError, match="OWNER_EPOCH_BACKWARDS"):
        zero.raise_owner_epoch(True)
    assert type(zero.owner_epoch) is int
    assert zero.owner_epoch == 0


# ---------------------------------------------------------------- 4. the ledger after a restart


def _ledger(
    store: Any = None,
    *,
    after_restart: bool = False,
    checkpoint: Any = None,
    start: LedgerStart | None = None,
) -> tuple[SpendLedger, FakeSpendStore]:
    """G16: a handle is told its start. ``after_restart`` opens it in a new restart,
    otherwise in a new first start; ``start`` gives the start itself."""
    raw = FakeSpendStore()
    if start is None:
        start = LedgerStart.restart() if after_restart else LedgerStart.first()
    ledger = SpendLedger(
        store=store if store is not None else raw,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=start,
        checkpoint=checkpoint,
    )
    return ledger, raw


def _open_envelope(ledger: SpendLedger, envelope: str = "envl-1", amount: int = 300) -> None:
    ledger.open_envelope(
        envelope_id=envelope, env_id=ENV, month=DEC, amount=amount, monthly_cap=1000
    )


def _alloc(ledger: SpendLedger, n: int, amount: int = 100) -> str:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id=ENV,
        month=DEC,
        amount_max=amount,
    )
    return f"alloc-{n}"


def _apply(ledger: SpendLedger, seq: int = 9, witness_hash: str = WH, **kw: Any) -> Any:
    args: dict[str, Any] = {"usage_floor": {}, "void_envelopes": frozenset()}
    args.update(kw)
    return ledger.apply_restore(witness_seq=seq, witness_hash=witness_hash, **args)


def _restored_store() -> tuple[FakeSpendStore, str]:
    """A backup's records: an allocation of 100 with 10 used and a hold standing."""
    first, store = _ledger()
    _open_envelope(first)
    a = _alloc(first, 1)
    first.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10)
    first.charge(alloc_id=a, charge_id="c-1", actual_confirmed=10, pending_unknown=0)
    old = FakeSpendStore()
    old.entries.extend(store.entries)
    return old, a


def _raw_kinds(raw: FakeSpendStore) -> list[str]:
    return [e.body.kind for e in raw.entries]


def test_a_handle_built_after_a_restart_gives_no_new_spending_before_the_restore() -> None:
    store, a = _restored_store()
    ledger, _ = _ledger(store, after_restart=True)
    assert (ledger.after_restart, ledger.restore_pending) == (True, True)
    before = list(store.entries)
    # the three records that start something new, asked of the handle itself
    assert _reason(lambda: ledger.hold_call(alloc_id=a, hold_id="h2", month=DEC, amount=10)) == (
        "RESTORE_NOT_APPLIED"
    )
    assert _reason(lambda: _alloc(ledger, 2)) == "RESTORE_NOT_APPLIED"
    assert (
        _reason(
            lambda: ledger.hold_next_month(
                hold_id="nm-1", alloc_id=a, month="2027-01", call_id="c1", amount=5
            )
        )
        == "RESTORE_NOT_APPLIED"
    )
    # also the hold id that is already there (no answer from the old records)
    assert _reason(lambda: ledger.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10)) == (
        "RESTORE_NOT_APPLIED"
    )
    assert store.entries == before
    assert _pending(ledger)
    # what already happened can still be written down, and reading is as ever
    ledger.charge(alloc_id=a, charge_id="c-2", actual_confirmed=25, pending_unknown=0)
    assert ledger.state().month_usage(DEC) == 100
    assert _raw_kinds(store)[len(before) :] == ["CHARGE"]
    # the restore is applied: its records, the last of them RESTORE_APPLIED
    done = _apply(ledger)
    assert done.sealed == (a,)
    assert _raw_kinds(store)[len(before) + 1 :] == ["ALLOCATION_SEAL", "RESTORE_APPLIED"]
    last = store.entries[-1].body
    assert isinstance(last, AppliedRestore)
    assert (last.witness_seq, last.witness_hash) == (9, WH)
    assert (ledger.after_restart, ledger.restore_pending) == (True, False)
    # G21 changed this expectation: RECOVERING until the owner's signed resume (R12)
    assert _reason(lambda: _alloc(ledger, 2)) == "RECOVERING"
    owner_resumes_restore(ledger, 9)
    # from here the ledger's own rules decide again: the old allocation is sealed, a new
    # one is given
    assert _reason(lambda: ledger.hold_call(alloc_id=a, hold_id="h3", month=DEC, amount=1)) == (
        "ABOVE_ALLOCATION"
    )
    b = _alloc(ledger, 2)
    ledger.hold_call(alloc_id=b, hold_id="h4", month=DEC, amount=10)


def test_a_handle_told_a_first_start_spends_on_an_empty_ledger_only() -> None:
    """G16 changed this test (it was
    ``test_a_handle_that_was_not_built_after_a_restart_is_as_before``): G15 left a handle
    that was not told of the restart spending as before (its judgement point 1). Now
    every handle is told its start, there is no default, and one told "first start" on
    a store that holds records gives no new spending."""
    store, a = _restored_store()
    ledger, _ = _ledger(store)  # told: a first start
    assert (ledger.after_restart, ledger.restore_pending) == (False, False)
    before = list(store.entries)
    assert _reason(lambda: ledger.hold_call(alloc_id=a, hold_id="h2", month=DEC, amount=10)) == (
        "NOT_FIRST_START"
    )
    assert _reason(lambda: _alloc(ledger, 2)) == "NOT_FIRST_START"
    assert store.entries == before
    # it still records an application (the record is written whoever applies), and
    # stays shut: it was not a first start
    _apply(ledger)
    assert _raw_kinds(store)[-1] == "RESTORE_APPLIED"
    assert _reason(lambda: _alloc(ledger, 2)) == "NOT_FIRST_START"
    # the start is always told, as a ``LedgerStart``
    with pytest.raises(TypeError):
        SpendLedger(store=FakeSpendStore(), signer=p1_signer())  # type: ignore[call-arg]
    for bad in (True, False, "FIRST", None, 1):
        with pytest.raises(TypeError, match="start"):
            SpendLedger(store=FakeSpendStore(), signer=p1_signer(), start=bad)  # type: ignore[arg-type]


def test_the_application_is_recorded_once_per_witness_head() -> None:
    store, _a = _restored_store()
    ledger, _ = _ledger(store, after_restart=True)
    _apply(ledger)
    count = len(store.entries)
    last = store.entries[-1].body
    assert isinstance(last, AppliedRestore)
    key = idempotency_key(last)
    assert key == "restore_applied:9"
    assert last.start_id == ledger.start.start_id  # G16: the record names its start
    assert ledger.state().entry_by_key(key) == store.entries[-1]
    # applied again after it ended. G16 (review P136, low 2) changed this: before, the
    # second application went through (writing nothing) and opened a new handle; now it
    # is refused, to this handle and to a new one, which stays shut
    assert _reason(lambda: _apply(ledger)) == "RESTORE_ALREADY_APPLIED"
    again, _ = _ledger(store, after_restart=True)
    assert _pending(again)
    assert _reason(lambda: _alloc(again, 3)) == "RESTORE_NOT_APPLIED"
    assert _reason(lambda: _apply(again)) == "RESTORE_ALREADY_APPLIED"
    assert _pending(again)
    assert len(store.entries) == count
    # the same witness seq with another hash is not the same restore
    other, _ = _ledger(store, after_restart=True)
    with pytest.raises(SpendConflictError):
        _apply(other, witness_hash=OTHER_WH)
    assert _pending(other)
    assert len(store.entries) == count
    # a later restore (another witness head) is a new record
    owner_resumes_restore(ledger, 9)  # G21 changed: RECOVERING until the owner resumes
    count = len(store.entries)
    _alloc(ledger, 3)
    later, _ = _ledger(store, after_restart=True)
    done = _apply(later, seq=12)
    assert done.sealed == ("alloc-1", "alloc-3")  # a seal names its head (G13): both again
    assert _raw_kinds(store)[count:] == [
        "ALLOCATE",
        "ALLOCATION_SEAL",
        "ALLOCATION_SEAL",
        "RESTORE_APPLIED",
    ]
    assert later.state().entry_by_key("restore_applied:12") == store.entries[-1]
    assert not _pending(later)
    # the head is checked in the record's own form before anything is written
    for bad in ({"seq": 0}, {"witness_hash": "x"}):
        fresh, _ = _ledger(store, after_restart=True)
        with pytest.raises(ValueError, match="validation error"):
            _apply(fresh, **bad)
        assert _pending(fresh)


def test_the_record_is_taken_only_when_no_allocation_is_left_open() -> None:
    """The ledger's own rule for the record: every allocation is released or sealed.
    A caller cannot write "applied" over an allocation the restore did not close."""
    ledger, raw = _ledger()
    _open_envelope(ledger)
    a = _alloc(ledger, 1)
    b = _alloc(ledger, 2)
    mark = AppliedRestore(witness_seq=9, witness_hash=WH, start_id="0" * 32)
    assert _reason(lambda: ledger.state().check(mark)) == "RESTORE_NOT_COMPLETE"
    ledger.release(alloc_id=a, release_id="r-a", release_amount=100)
    assert _reason(lambda: ledger.state().check(mark)) == "RESTORE_NOT_COMPLETE"
    ledger.seal_allocation(alloc_id=b, witness_seq=9, witness_hash=WH)
    ledger.state().check(mark)  # released and sealed: taken
    # through the writer: an allocation that slips in while the restore is applied
    # (another handle on the store) stops the record, and the handle stays shut
    store, _a = _restored_store()
    pending, _ = _ledger(store, after_restart=True)
    other, _ = _ledger(store, start=applied_restart())  # G16: a handle that spends here
    real_close = pending.close_envelope

    def close_then_another_allocates(*, envelope_id: str) -> Any:
        entry_ = real_close(envelope_id=envelope_id)
        _open_envelope(other, "envl-2")
        other.allocate(
            alloc_id="alloc-late",
            run_plan_id="plan-late",
            run_id="run-late",
            env_id=ENV,
            month=DEC,
            amount_max=5,
        )
        return entry_

    pending.close_envelope = close_then_another_allocates  # type: ignore[method-assign]
    assert _reason(lambda: _apply(pending, void_envelopes=frozenset({"envl-1"}))) == (
        "RESTORE_NOT_COMPLETE"
    )
    assert _pending(pending)
    assert "RESTORE_APPLIED" not in _raw_kinds(store)
    pending.close_envelope = real_close  # type: ignore[method-assign]
    done = _apply(pending, void_envelopes=frozenset({"envl-1"}))  # again: the late one is sealed
    assert done.sealed == ("alloc-late",)
    assert _raw_kinds(store)[-2:] == ["ALLOCATION_SEAL", "RESTORE_APPLIED"]
    assert not _pending(pending)
    assert raw.entries  # (the first ledger of this test is untouched by the second part)


def test_a_restore_that_fails_in_the_middle_leaves_the_handle_shut() -> None:
    store, _a = _restored_store()
    ledger, _ = _ledger(store, after_restart=True)
    real_append = store.append_conditional
    calls = [0]

    def fail_the_second(entry_: Any, expected_head_seq: int) -> Any:
        calls[0] += 1
        if calls[0] == 2:
            raise OSError("injected")
        return real_append(entry_, expected_head_seq)

    store.append_conditional = fail_the_second  # type: ignore[method-assign, assignment]
    with pytest.raises(SpendStoreError):
        _apply(ledger, usage_floor={DEC: 500})
    assert _raw_kinds(store)[-1] == "ALLOCATION_SEAL"  # the seal went in, the floor did not
    assert _pending(ledger)
    # G19: still refused; the reason now names the stop of the failed write first (G18:
    # the handle stopped; the restore was not applied either)
    assert _reason(lambda: _alloc(ledger, 2)) == "SPENDING_STOPPED"
    assert _pending(ledger)
    store.append_conditional = real_append  # type: ignore[method-assign]
    done = _apply(ledger, usage_floor={DEC: 500})
    assert (done.sealed, done.floors) == ((), (DEC,))
    assert _raw_kinds(store)[-2:] == ["USAGE_FLOOR", "RESTORE_APPLIED"]
    assert not _pending(ledger)


class _MemCheckpoint:
    def __init__(self) -> None:
        self.data: bytes | None = None

    def load(self) -> bytes | None:
        return self.data

    def save(self, data: bytes) -> None:
        self.data = data


def test_the_record_goes_through_the_mark_and_the_admin_channel_while_stopped() -> None:
    # the mark (checkpoint): a state that holds the record is saved and read again
    store, _a = _restored_store()
    checkpoint = _MemCheckpoint()
    ledger, _ = _ledger(store, after_restart=True, checkpoint=checkpoint)
    _apply(ledger)
    assert checkpoint.data is not None
    warm, _ = _ledger(store, checkpoint=checkpoint)
    assert warm.state().entry_by_key("restore_applied:9") == store.entries[-1]
    assert warm.state().head_seq == len(store.entries)
    # the admin channel: a restore is applied while stopped, its last record included
    raw, _a = _restored_store()
    stopped = [True]
    service = LedgerAdminService(
        backend=FakeBackend(raw),
        audit=FakeAudit(),
        clock=FakeClock(),
        p1_uid=os.getuid(),
        is_stopped=lambda: stopped[0],
    )
    behind, _ = _ledger(LedgerAdminStore(SocketPairLink(service)), after_restart=True)
    _apply(behind)
    assert _raw_kinds(raw)[-2:] == ["ALLOCATION_SEAL", "RESTORE_APPLIED"]
    assert not _pending(behind)


# ---------------------------------------------------------------- 5. the restored P1


def test_a_restored_p1s_ledger_refuses_a_direct_hold_until_the_restore_is_applied() -> None:
    """G14's second remaining duty: a caller that goes around the entrance and asks the
    restored ledger itself. The handle P1's start built answers."""
    chain, backup = _history()
    # the restored P1 before its restore is applied (the glue tells the handle)
    told = Chain(
        durable=chain.durable,
        entries=backup.entries,
        wall=chain.wall,
        restored=True,
        with_pep=False,
    )
    assert _pending(told.ledger)
    assert told.entrance is None
    direct = lambda: told.ledger.hold_call(  # noqa: E731
        alloc_id="alloc-run-1", hold_id="direct-1", month=DEC, amount=10
    )
    assert _reason(direct) == "RESTORE_NOT_APPLIED"
    assert _reason(lambda: told.start_run("plan-2", "run-2")) == "NOT_OPENED"
    assert (
        _reason(
            lambda: told.ledger.allocate(
                alloc_id="alloc-direct",
                run_plan_id="plan-2",
                run_id="run-2",
                env_id="env-1",
                month=DEC,
                amount_max=10,
            )
        )
        == "RESTORE_NOT_APPLIED"
    )
    assert told.raw_store.entries == list(backup.entries)
    # a first-start mark does not open an entrance on such a handle either
    assert _reason(
        lambda: _open(chain, first_start(witness=FakeWitness(), seen_head=None), ledger=told.ledger)
    ) == ("LEDGER_AFTER_RESTART")
    # the restore, applied by the part: the record is there and the handle is open
    decision, restored = chain.restore(backup)
    assert decision.open
    assert not _pending(restored.ledger)
    assert _kinds(restored)[-1] == "RESTORE_APPLIED"
    applied = restored.raw_store.entries[-1].body
    assert isinstance(applied, AppliedRestore)
    assert applied.witness_seq == decision.witness_head
    owner_resumes_restore(restored.ledger, decision.witness_head)  # G21 changed: R12
    # (what the old allocation may still take is the seal's rule, G13)
    assert (
        _reason(
            lambda: restored.ledger.hold_call(
                alloc_id="alloc-run-1", hold_id="direct-2", month=DEC, amount=10
            )
        )
        == "ABOVE_ALLOCATION"
    )


def test_a_blocked_restore_leaves_the_ledger_shut() -> None:
    chain, backup = _history()
    chain.witness.reachable = False
    decision, restored = chain.restore(backup)
    assert not decision.open
    assert _pending(restored.ledger)
    assert (
        _reason(
            lambda: restored.ledger.hold_call(
                alloc_id="alloc-run-1", hold_id="direct-1", month=DEC, amount=10
            )
        )
        == "RESTORE_NOT_APPLIED"
    )
    assert restored.raw_store.entries == list(backup.entries)


def test_a_handle_told_a_first_start_on_a_restored_store_gives_no_hold() -> None:
    """G16 closed the limit this test pinned for G15 (it was
    ``test_limit_a_handle_that_was_not_told_of_the_restart_still_gives_a_hold``): the
    stored records do not show that they were put back, and a handle that was not told
    of the restart gave a hold to a caller going around the entrance. Now every handle
    is told its start, and one told "first start" on a store that holds records gives
    no new spending. No entrance opens for it either (G14)."""
    chain, backup = _history()
    untold = Chain(durable=chain.durable, entries=backup.entries, wall=chain.wall, with_pep=False)
    assert untold.entrance is None
    assert untold.entrance_refused == "NOT_FIRST_START"
    assert not _pending(untold.ledger)
    before = _kinds(untold)
    with pytest.raises(SpendRefusedError, match=r"^NOT_FIRST_START$"):
        untold.ledger.hold_call(alloc_id="alloc-run-1", hold_id="direct-1", month=DEC, amount=10)
    assert _kinds(untold) == before


def test_the_canary_text_of_the_tests_is_not_a_key() -> None:
    """The test key of the mark is made at run time and differs per chain; nothing in
    the support code fixes it."""
    one, two = Chain(), Chain()
    assert one.durable.receipt_key != two.durable.receipt_key
    assert len(one.durable.receipt_key) == 32
    assert one.durable.receipt_key.hex() not in repr(one.durable)
    assert CANARY.encode() not in one.durable.receipt_key
    # a restored P1 keeps the key of its durable part (the PEPs that outlived it verify)
    chain, backup = _history()
    _decision, restored = chain.restore(backup)
    assert restored.durable.receipt_key == chain.durable.receipt_key


class _TakesAnything:
    """A verifier that would pass whatever it is asked: the door must not ask it about
    a mark that is not text."""

    key_generation = RECEIPT_KEY_GEN

    def __init__(self) -> None:
        self.asked: list[object] = []

    def verify(self, message: bytes, mac: str) -> bool:
        self.asked.append(mac)
        return True


def test_the_door_asks_its_verifier_about_a_text_mark_only() -> None:
    chain = _running()
    sealed = _sealed(chain)
    easy = _TakesAnything()
    chain.p3.entrance._verifier = easy  # the door's own part, replaced for this test
    for name, mac in (("a", None), ("b", 7), ("c", b"00"), ("d", ["00"])):
        fields = _fields(chain, name, sealed)
        _not_sent(chain, chain.p3.push({**fields, "mac": mac}, sealed), "RECEIPT_NOT_AUTHENTIC")
    missing = _fields(chain, "e", sealed)
    _not_sent(chain, chain.p3.push(missing, sealed), "RECEIPT_NOT_AUTHENTIC")
    assert easy.asked == []
    # (and a text mark is what it is asked about)
    assert chain.p3.push({**_fields(chain, "f", sealed), "mac": "00"}, sealed).written
    assert easy.asked == ["00"]


class _Shifting(Mapping[str, object]):
    """A caller's object that answers with the marked fields when it is first read and
    with other values afterwards."""

    def __init__(self, first: dict[str, object], later: dict[str, object]) -> None:
        self._first, self._later = first, later
        self._read: set[str] = set()

    def __getitem__(self, name: str) -> object:
        if name in self._read:
            return self._later[name]
        self._read.add(name)
        return self._first[name]

    def __iter__(self) -> Any:
        return iter(self._first)

    def __len__(self) -> int:
        return len(self._first)


def test_the_door_uses_its_own_copy_of_the_receipt() -> None:
    """What the mark was verified over is what the gate gets: the caller's object is
    read once."""
    chain = _running()
    sealed = _sealed(chain)
    marked = _marked(chain, "own", sealed)
    later = dict(marked)
    later.update(
        receipt_id="rcpt-later",
        destination_id=OTHER_DEST,
        expires_mono=1.0e9,
        approval_expires_mono=1.0e9,
        revocation_gen=10_000,
    )
    attempt = chain.p3.push(_Shifting(marked, later), sealed)
    assert attempt.written
    assert attempt.receipt_id == "rcpt-own"
    accepted = attempt.receipt
    assert accepted is not None
    assert accepted.model_dump() == {name: marked[name] for name in Receipt.model_fields}
