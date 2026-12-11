"""pre-3a G08: the SAG checks (C2 4.1-4.5) and the live_smoke rules (E 36, E.Z40).

Pure logic only: no file, socket, clock or random source. The audit port is a small
fake in this file. Special characters are built with ``chr`` so that this file stays
ASCII (docs/reviews/G08_SAG_CHECKS.md ch. 3).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent_core.safety import sag_checks as sag
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    LiveSmokeRefusedError,
    Profile,
    RequestOrderError,
    RequestRecordOrder,
    RequestStep,
    SagAuditFacts,
    SagLimits,
    SagRefusedError,
    StoreRequest,
    Target,
    admit,
    check_live_smoke_destinations,
    check_live_smoke_task,
    check_store,
    fingerprint,
)
from agent_core.types.errors import SafetyError

SCAN_KEY = b"s" * 32
AUDIT_KEY = b"a" * 32
CANARY = "CANARY-SAG-5d1e9b"
SECRET = "my-registered-secret-value-0001"  # noqa: S105 - a fake registered secret
MARKER = "PERSONAL-MARKER-77c1"  # a registered marker inside personal data (C2 14.2)
MAX_BYTES = 4096
MAX_DAYS = 30
RECORD_KEYS = frozenset({"run_id", "event"})  # G08c #5: the record shape live_smoke takes
LIMITS = SagLimits(
    max_bytes={t: MAX_BYTES for t in Target},
    max_retention_days={t: MAX_DAYS for t in Target},
    record_keys=RECORD_KEYS,
    max_record_bytes=MAX_BYTES,
)
BLOB_TARGETS = (
    Target.CONTEXT_IR,
    Target.REQUEST_RECORD,
    Target.MODEL_RESPONSE,
    Target.TOOL_OUTPUT,
    Target.CACHE,
    Target.BACKUP,
)
ENTROPY_32 = "ghijklmnopqrstuv" * 2  # 16 symbols twice: exactly 4.0 bits, 32 chars, not hex
HEX_64 = "0123456789abcdef" * 4  # exactly 4.0 bits too, but a hash's shape
# Fake samples, built in parts so the repository's secret scan does not match the source.
JWT = "eyJ" + "hbGciOiJub25lIn0." + "eyJzdWIiOiJhYmMifQ." + "c2lnbmF0dXJl"
AWS = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
PATTERN_SAMPLES = (
    "-----BEGIN " + "RSA PRIVATE KEY-----",
    AWS,
    "gh" + "p_" + "a" * 36,
    "github" + "_pat_" + "a" * 40,
    "sk-" + "ant-" + "a" * 20,
    "sk-" + "a" * 32,
    "xo" + "xb-" + "a" * 10,
    "AI" + "za" + "a" * 35,
    JWT,
)
# Named ids: the values look like credentials and must not appear in test ids or logs.
PATTERN_IDS = ("private-key", "aws", "github", "github-pat", "anthropic", "openai", "slack",
               "google", "jwt")  # fmt: skip
LRM = chr(0x200E)
ZWSP = chr(0x200B)
BACKSLASH = chr(92)


def _scanner(**kw: Any) -> CredentialScanner:
    base: dict[str, Any] = {
        "scan_key": SCAN_KEY,
        "fingerprints": frozenset({fingerprint(SECRET, SCAN_KEY)}),
        "canaries": (CANARY, MARKER),
    }
    base.update(kw)
    return CredentialScanner(**base)


def _req(**kw: Any) -> StoreRequest:
    base: dict[str, Any] = {
        "target": Target.TOOL_OUTPUT,
        "form": Form.BODY,
        "data": b"plain synthetic text",
        "labels": frozenset({Label.INTERNAL}),
        "encryption_key_id": "run-key-1",
        "lineage_ref": "lineage-1",
        "retention_days": 7,
        "profile": Profile.STANDARD,
    }
    base.update(kw)
    if base["target"] is Target.REQUEST_RECORD and "head" not in base:
        # G12: a request's body is shown with its head (REQUEST_HEAD_REQUIRED without);
        # G13: in every form. These tests are about the other rules, so a clean head
        # goes with it.
        base["head"] = b"POST /v1/messages\n"
    return StoreRequest(**base)


def _check(req: StoreRequest, scanner: CredentialScanner | None = None) -> SagAuditFacts:
    return check_store(req, scanner=scanner or _scanner(), limits=LIMITS, audit_key=AUDIT_KEY)


def _reasons(**kw: Any) -> tuple[str, ...]:
    return _check(_req(**kw)).reasons


def _rules(text: str) -> set[str]:
    return {f.rule for f in _scanner().scan(text.encode(), AUDIT_KEY)}


class _Audit:
    def __init__(self, fail: Exception | None = None) -> None:
        self.facts: list[SagAuditFacts] = []
        self.fail = fail

    def record(self, facts: SagAuditFacts) -> None:
        self.facts.append(facts)
        if self.fail is not None:
            raise self.fail


def _admit(req: StoreRequest, audit: _Audit | None = None) -> SagAuditFacts:
    return admit(
        req, scanner=_scanner(), limits=LIMITS, audit_key=AUDIT_KEY, audit=audit or _Audit()
    )


# ================================================================== 1. allowed, and the facts


def test_a_plain_write_is_allowed_and_audited() -> None:
    audit = _Audit()
    facts = _admit(_req(), audit)
    assert facts.decision == "ALLOWED"
    assert facts.reasons == ()
    assert audit.facts == [facts]
    record = facts.to_record()
    assert set(record) == {
        "rules_version", "decision", "reasons", "target", "form", "profile", "labels",
        "size", "data_hash", "action_hash", "findings",
    }  # fmt: skip
    assert record["target"] == "TOOL_OUTPUT"
    assert record["form"] == "BODY"
    assert record["labels"] == ["internal"]
    assert record["size"] == len(b"plain synthetic text")
    json.dumps(record)


def test_the_data_hash_is_keyed() -> None:
    one = _check(_req())
    again = _check(_req())
    other_key = check_store(_req(), scanner=_scanner(), limits=LIMITS, audit_key=b"b" * 32)
    other_data = _check(_req(data=b"other synthetic text"))
    assert one.data_hash == again.data_hash
    assert one.data_hash != other_key.data_hash
    assert one.data_hash != other_data.data_hash
    assert one.action_hash != _check(_req(target=Target.ARTIFACT)).action_hash


# ================================================================== 2. labels (C2 3.2)


def test_no_label_means_confidential_and_unclassified() -> None:
    facts = _check(_req(labels=frozenset(), lineage_ref=None))
    assert facts.labels == ("confidential", "unclassified")
    assert facts.reasons == ("LINEAGE_REQUIRED",)


def test_unclassified_is_handled_as_confidential() -> None:
    reasons = _reasons(labels=frozenset({Label.UNCLASSIFIED}), encryption_key_id=None,
                       lineage_ref=None)  # fmt: skip
    assert reasons == ("ENCRYPTION_REQUIRED", "LINEAGE_REQUIRED")


@pytest.mark.parametrize("target", list(Target))
@pytest.mark.parametrize("form", list(Form))
def test_a_credential_label_is_never_stored(target: Target, form: Form) -> None:
    facts = _check(_req(target=target, form=form, labels=frozenset({Label.CREDENTIAL})))
    assert facts.decision == "DENIED"
    assert facts.reasons[0] == "CREDENTIAL_LABEL"


# ============================================================ 3. credentials (C2 4.1 (2), 14.2)


def _credential_samples() -> list[str]:
    return [CANARY, MARKER, SECRET, AWS, ENTROPY_32]


@pytest.mark.parametrize("profile", list(Profile))
@pytest.mark.parametrize("form", list(Form))
@pytest.mark.parametrize("target", list(Target))
def test_c2_14_2_no_credential_or_marker_is_stored_anywhere(
    target: Target, form: Form, profile: Profile
) -> None:
    for sample in _credential_samples():
        data = f"note: {sample} end".encode()
        req = _req(target=target, form=form, profile=profile, data=data)
        with pytest.raises(SagRefusedError) as caught:
            _admit(req)
        assert "CREDENTIAL_FOUND" in caught.value.reasons


@pytest.mark.parametrize("text", [CANARY.upper(), CANARY.lower()], ids=["upper", "lower"])
def test_a_canary_is_found_whatever_its_case(text: str) -> None:
    assert "CANARY" in _rules(f"x {text} y")


@pytest.mark.parametrize("sep", [LRM, ZWSP, chr(0x2066), chr(0x00AD), chr(0xFE0F)])
def test_a_canary_split_by_format_characters_is_found(sep: str) -> None:
    assert "CANARY" in _rules(sep.join(CANARY))


def test_a_fullwidth_canary_is_found() -> None:
    wide = "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in CANARY)
    assert wide != CANARY
    assert "CANARY" in _rules(wide)


@pytest.mark.parametrize(
    "encode",
    [
        lambda s: "".join(f"%{b:02X}" for b in s.encode()),
        lambda s: "".join(f"{BACKSLASH}u{ord(c):04x}" for c in s),
        lambda s: "".join(f"&#{ord(c)};" for c in s),
        lambda s: "".join(f"&#x{ord(c):x};" for c in s),
    ],
    ids=["percent", "backslash-u", "html-decimal", "html-hex"],
)
def test_an_encoded_canary_is_found(encode: Any) -> None:
    text = encode(CANARY)
    assert CANARY.lower() not in text.lower()
    assert "CANARY" in _rules(text)


def test_a_registered_secret_is_found_by_its_keyed_fingerprint() -> None:
    assert "FINGERPRINT" in _rules(f"token={SECRET};")
    assert "FINGERPRINT" not in _rules("token=another-value-not-registered;")
    scanner = _scanner()
    assert SECRET not in repr(vars(scanner))
    assert fingerprint(SECRET, SCAN_KEY) != fingerprint(SECRET, b"t" * 32)


@pytest.mark.parametrize("sample", PATTERN_SAMPLES, ids=PATTERN_IDS)
def test_each_credential_pattern_is_found(sample: str) -> None:
    assert "PATTERN" in _rules(f"value {sample} end")


def test_the_patterns_are_the_g05_inspectors() -> None:
    from agent_core_egress import inspector

    assert [p.pattern for p in sag.PATTERNS] == [p.pattern for p in inspector._PATTERNS]


def test_a_long_random_token_is_found_by_its_entropy() -> None:
    assert sag.ENTROPY_BITS == 4.0
    assert sag.MIN_TOKEN_CHARS == 32
    assert _rules(f"x {ENTROPY_32} y") == {"ENTROPY"}
    assert _rules(f"x {ENTROPY_32[:-1]} y") == set()  # 31 chars
    assert _rules(f"x {'ghijklmnopqrstu' * 3} y") == set()  # 15 symbols: below 4.0 bits
    assert _rules(f"x {HEX_64} y") == set()  # a hash's shape
    assert _rules(f"x {HEX_64.upper()} y") == set()


def test_findings_name_the_rule_and_place_but_not_the_value() -> None:
    findings = _scanner().scan(f"aa {CANARY} bb".encode(), AUDIT_KEY)
    canary = [f for f in findings if f.rule == "CANARY" and f.view == "raw"]
    assert canary
    assert (canary[0].start, canary[0].end) == (3, 3 + len(CANARY))
    assert CANARY not in repr(findings)
    assert CANARY.lower() not in repr(findings).lower()


# ============================================================ 4. targets, labels, forms (C2 4.2)


@pytest.mark.parametrize("target", [Target.JOURNAL, Target.LOG])
def test_the_journal_and_logs_take_records_only(target: Target) -> None:
    for labels in ({Label.PUBLIC}, {Label.PERSONAL}, {Label.CONFIDENTIAL}):
        facts = _check(_req(target=target, form=Form.BODY, labels=frozenset(labels)))
        assert facts.reasons == ("BODY_NOT_ALLOWED",)
        assert _check(_req(target=target, form=Form.RECORD, labels=frozenset(labels))).reasons == ()


@pytest.mark.parametrize("target", BLOB_TARGETS)
def test_a_body_blob_needs_its_encryption_key(target: Target) -> None:
    public = frozenset({Label.PUBLIC})
    assert _reasons(target=target, labels=public, encryption_key_id=None) == (
        "ENCRYPTION_REQUIRED",
    )
    assert _reasons(target=target, labels=public) == ()
    assert _reasons(target=target, form=Form.RECORD, labels=public, encryption_key_id=None) == ()


@pytest.mark.parametrize("label", [Label.CONFIDENTIAL, Label.PERSONAL, Label.UNCLASSIFIED])
def test_the_persistent_cache_takes_public_and_internal_only(label: Label) -> None:
    labels = frozenset({Label.PUBLIC, label})
    assert _reasons(target=Target.CACHE, labels=labels) == ("LABEL_NOT_ALLOWED_FOR_TARGET",)
    for ok in (Label.PUBLIC, Label.INTERNAL):
        assert _reasons(target=Target.CACHE, labels=frozenset({ok})) == ()


def test_an_artifact_follows_the_general_rule_only() -> None:
    public = frozenset({Label.PUBLIC})
    assert _reasons(target=Target.ARTIFACT, labels=public, encryption_key_id=None) == ()
    assert _reasons(target=Target.ARTIFACT, labels=frozenset({Label.CONFIDENTIAL}),
                    encryption_key_id=None) == ("ENCRYPTION_REQUIRED",)  # fmt: skip


@pytest.mark.parametrize("label", [Label.CONFIDENTIAL, Label.PERSONAL])
@pytest.mark.parametrize("target", [*BLOB_TARGETS, Target.ARTIFACT])
def test_confidential_and_personal_bodies_need_encryption_and_lineage(
    target: Target, label: Label
) -> None:
    labels = frozenset({label})
    expected_label_reason = ("LABEL_NOT_ALLOWED_FOR_TARGET",) if target is Target.CACHE else ()
    assert _reasons(target=target, labels=labels, lineage_ref=None) == (
        *expected_label_reason,
        "LINEAGE_REQUIRED",
    )
    assert _reasons(target=target, labels=labels, encryption_key_id=None, lineage_ref=None) == (
        *expected_label_reason,
        "ENCRYPTION_REQUIRED",
        "LINEAGE_REQUIRED",
    )
    assert _reasons(target=target, labels=labels) == expected_label_reason
    assert _reasons(target=target, form=Form.RECORD, labels=labels, lineage_ref=None,
                    encryption_key_id=None) == expected_label_reason  # fmt: skip


# ================================================================== 5. size and retention


@pytest.mark.parametrize("target", list(Target))
def test_the_size_limit_is_inclusive(target: Target) -> None:
    form = Form.RECORD
    # G13 changed this for REQUEST_RECORD: its record carries a head now (``_req`` adds a
    # clean one), and the head counts for the size as the data does
    room = MAX_BYTES - (len(b"POST /v1/messages\n") if target is Target.REQUEST_RECORD else 0)
    assert _reasons(target=target, form=form, data=b"x" * room) == ()
    assert _reasons(target=target, form=form, data=b"x" * (room + 1)) == ("TOO_LARGE",)


def test_a_too_large_write_is_refused_before_it_is_scanned() -> None:
    class Spy(CredentialScanner):
        calls = 0

        def scan(  # G08c #3: the form tells a RECORD's paths apart
            self, data: bytes, audit_key: bytes, *, form: Form | None = None
        ) -> tuple[sag.Finding, ...]:
            Spy.calls += 1
            return super().scan(data, audit_key, form=form)

    spy = Spy(scan_key=SCAN_KEY, fingerprints=frozenset(), canaries=(CANARY,))
    big = (CANARY + " ").encode() * 1000
    assert len(big) > MAX_BYTES
    facts = _check(_req(data=big), spy)
    assert facts.reasons == ("TOO_LARGE",)
    assert facts.findings == ()
    assert Spy.calls == 0
    _check(_req(), spy)
    assert Spy.calls == 1


@pytest.mark.parametrize("target", list(Target))
def test_the_retention_limit_is_inclusive(target: Target) -> None:
    form = Form.RECORD
    assert _reasons(target=target, form=form, retention_days=MAX_DAYS) == ()
    assert _reasons(target=target, form=form, retention_days=MAX_DAYS + 1) == (
        "RETENTION_TOO_LONG",
    )


def test_the_limits_name_every_target() -> None:
    partial: dict[Target, int] = {t: 1 for t in Target if t is not Target.BACKUP}
    with pytest.raises(SagRefusedError) as info:
        SagLimits(max_bytes=partial, max_retention_days={t: 1 for t in Target},
                  record_keys=RECORD_KEYS, max_record_bytes=1)  # fmt: skip
    assert info.value.reasons == ("BAD_LIMITS",)
    bads: tuple[Any, ...] = (-1, True, 1.5)  # wrong values on purpose
    for bad in bads:
        with pytest.raises(SagRefusedError):
            SagLimits(max_bytes={t: bad for t in Target}, max_retention_days={t: 1 for t in Target},
                      record_keys=RECORD_KEYS, max_record_bytes=1)  # fmt: skip


# ================================================================== 6. live_smoke (E 36)


@pytest.mark.parametrize("target", list(Target))
def test_live_smoke_stores_no_body_anywhere(target: Target) -> None:
    labels = frozenset({Label.PUBLIC})
    live = Profile.LIVE_SMOKE
    reasons = _reasons(target=target, form=Form.BODY, labels=labels, profile=live)
    assert reasons[-1] == "LIVE_SMOKE_BODY"
    record = b'{"run_id": "run-1", "event": "done"}'  # G08c #5: in the owner's record shape
    assert _reasons(target=target, form=Form.RECORD, data=record, labels=labels, profile=live) == ()


def test_live_smoke_needs_a_task_marked_synthetic_true() -> None:
    live = Profile.LIVE_SMOKE
    check_live_smoke_task(live, {"synthetic": True})
    for task in ({"synthetic": "true"}, {"synthetic": 1}, {"synthetic": None}, {},
                 {"synthetic": False}):  # fmt: skip
        with pytest.raises(LiveSmokeRefusedError) as info:
            check_live_smoke_task(live, task)
        assert info.value.reasons == ("NOT_SYNTHETIC",)
    for task in ({}, {"synthetic": "true"}):
        check_live_smoke_task(Profile.STANDARD, task)


def test_live_smoke_registers_exactly_one_destination() -> None:
    live = Profile.LIVE_SMOKE
    check_live_smoke_destinations(live, ["fake-model"])
    check_live_smoke_destinations(live, ["fake-model", "fake-model"])
    for ids in ([], ["a", "b"]):
        with pytest.raises(LiveSmokeRefusedError) as info:
            check_live_smoke_destinations(live, ids)
        assert info.value.reasons == ("DESTINATIONS_NOT_ONE",)
    check_live_smoke_destinations(Profile.STANDARD, ["a", "b"])


# ================================================================== 7. the order of the checks


def test_the_reasons_follow_the_order_of_the_checks() -> None:
    req = _req(
        target=Target.JOURNAL,
        form=Form.BODY,
        labels=frozenset({Label.CREDENTIAL}),
        data=f"x {CANARY} y".encode(),
        retention_days=MAX_DAYS + 1,
        profile=Profile.LIVE_SMOKE,
    )
    assert _check(req).reasons == (
        "CREDENTIAL_LABEL",
        "CREDENTIAL_FOUND",
        "BODY_NOT_ALLOWED",
        "RETENTION_TOO_LONG",
        "LIVE_SMOKE_BODY",
    )


# ================================================================== 8. the audit (C2 4.1, 4.5)


def test_a_refusal_is_audited_then_raised() -> None:
    audit = _Audit()
    with pytest.raises(SagRefusedError) as info:
        _admit(_req(target=Target.JOURNAL), audit)
    assert info.value.reasons == ("BODY_NOT_ALLOWED",)
    assert len(audit.facts) == 1
    assert audit.facts[0].decision == "DENIED"
    assert info.value.facts is audit.facts[0]
    assert isinstance(info.value, SafetyError)
    assert info.value.code == "SAG_REFUSED"


def test_a_failed_audit_stops_even_an_allowed_write() -> None:
    cause = OSError("sink is gone")
    audit = _Audit(fail=cause)
    with pytest.raises(SagRefusedError) as info:
        _admit(_req(), audit)
    assert info.value.reasons == ("AUDIT_FAILED",)
    assert info.value.__cause__ is cause
    assert len(audit.facts) == 1
    assert audit.facts[0].decision == "ALLOWED"


def test_c2_14_2_no_marker_in_audits_errors_or_findings() -> None:
    found = 0
    samples = [
        _req(labels=frozenset({Label.PERSONAL}), data=f"name {MARKER}".encode()),
        _req(target=Target.JOURNAL, labels=frozenset({Label.CONFIDENTIAL}),
             data=f"body {MARKER} {CANARY}".encode()),
        _req(profile=Profile.LIVE_SMOKE, data=f"{SECRET} {MARKER}".encode()),
        _req(labels=frozenset({Label.PUBLIC}), data=b"no marker at all"),
    ]  # fmt: skip
    for req in samples:
        audit = _Audit()
        try:
            _admit(req, audit)
        except SagRefusedError as exc:
            text = str(exc) + repr(exc) + repr(exc.reasons) + repr(exc.args)
            found += sum(m.lower() in text.lower() for m in (MARKER, CANARY, SECRET))
        for facts in audit.facts:
            text = json.dumps(facts.to_record()) + repr(facts)
            found += sum(m.lower() in text.lower() for m in (MARKER, CANARY, SECRET))
    assert found == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"data": f"str {MARKER}"},
        {"labels": frozenset({"public"})},
        {"labels": {Label.PUBLIC}},
        {"target": "JOURNAL"},
        {"form": "BODY"},
        {"profile": "live_smoke"},
        {"retention_days": True},
        {"retention_days": -1},
        {"encryption_key_id": ""},
        {"lineage_ref": MARKER.encode()},
    ],
)
def test_a_malformed_request_is_refused_without_its_content(bad: dict[str, Any]) -> None:
    with pytest.raises(SagRefusedError) as info:
        _req(**bad)
    assert info.value.reasons == ("BAD_REQUEST",)
    assert MARKER.lower() not in (str(info.value) + repr(info.value)).lower()


def test_the_scanner_and_audit_keys_are_checked() -> None:
    for kw, reason in (
        ({"scan_key": b"k" * 31}, "KEY_TOO_SHORT"),
        ({"canaries": ("short",)}, "CANARY_TOO_SHORT"),
        ({"fingerprints": frozenset({"not-hex"})}, "BAD_FINGERPRINT"),
    ):
        with pytest.raises(SagRefusedError) as info:
            _scanner(**kw)
        assert info.value.reasons == (reason,)
    with pytest.raises(SagRefusedError) as info:
        check_store(_req(), scanner=_scanner(), limits=LIMITS, audit_key=b"a" * 31)
    assert info.value.reasons == ("KEY_TOO_SHORT",)
    with pytest.raises(SagRefusedError) as info:
        check_store(_req(), scanner=_scanner(), limits=LIMITS, audit_key=SCAN_KEY)
    assert info.value.reasons == ("KEYS_NOT_SEPARATE",)


# ============================================================ 9. request record order (C2 4.3)

ORDER = [
    RequestStep.BUILT,
    RequestStep.SAG_ADMITTED,
    RequestStep.EGRESS_CHECKED,
    RequestStep.RECORD_STORED,
    RequestStep.PERMIT_CONSUMED,
    RequestStep.INSPECTED,
    RequestStep.SENT,
]


def test_the_steps_go_in_order_and_only_inspected_may_send() -> None:
    order = RequestRecordOrder()
    for step in ORDER:
        assert order.may_send() is (step is RequestStep.SENT)  # the step before is INSPECTED
        order.advance(step)
        assert order.state is step
    assert order.may_send() is False


@pytest.mark.parametrize("skip", range(1, len(ORDER)))
def test_a_step_cannot_be_skipped(skip: int) -> None:
    order = RequestRecordOrder()
    for step in ORDER[:skip]:
        order.advance(step)
    for later in ORDER[skip + 1 :]:
        with pytest.raises(RequestOrderError) as info:
            order.advance(later)
        assert info.value.reasons == ("OUT_OF_ORDER",)
    with pytest.raises(RequestOrderError):
        order.advance(ORDER[skip - 1])  # the same step again
    if skip >= 2:
        with pytest.raises(RequestOrderError):
            order.advance(ORDER[skip - 2])  # back
    assert order.state is ORDER[skip - 1]


def test_a_sag_refusal_ends_the_request() -> None:
    order = RequestRecordOrder()
    order.advance(RequestStep.BUILT)
    order.sag_refused()
    assert order.state is RequestStep.REFUSED
    for step in ORDER:
        with pytest.raises(RequestOrderError):
            order.advance(step)
    assert order.may_send() is False
    late = RequestRecordOrder()
    late.advance(RequestStep.BUILT)
    late.advance(RequestStep.SAG_ADMITTED)
    with pytest.raises(RequestOrderError):
        late.sag_refused()  # the SAG decides once, right after the build
    with pytest.raises(RequestOrderError):
        RequestRecordOrder().sag_refused()
