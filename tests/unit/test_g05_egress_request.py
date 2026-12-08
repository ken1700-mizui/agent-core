"""G05 (pre-3a): the Egress Gateway's request shape and checks.

docs/reviews/G05_EGRESS_REQUEST.md. C2 5.1-5.3 and 5.6, C1 9.2 and 9.5: the
destination registry and its data policy, CanonicalRequest, the keyed
request_hash, the sealed request, the deterministic HTTP/1.1 build, EgressCheck
and the Final Egress Inspector. Pure logic: no socket, no real destination.
"""

from __future__ import annotations

import ast
import hashlib
import json
import random
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core_egress.check import Approval, egress_check
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    DestinationRegistry,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.inspector import FinalEgressInspector, fingerprint
from agent_core_egress.request import (
    CanonicalRequest,
    Credential,
    build_http11,
    canonicalize,
    request_hash,
    seal,
    verify_seal,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
KEY = b"k" * 32
OTHER_KEY = b"q" * 32
T0 = datetime(2026, 12, 1, tzinfo=UTC)
NOW = T0 + timedelta(days=10)
PUBLIC = DataLabel.PUBLIC
INTERNAL = DataLabel.INTERNAL
CONFIDENTIAL = DataLabel.CONFIDENTIAL
PERSONAL = DataLabel.PERSONAL
CREDENTIAL = DataLabel.CREDENTIAL
UNCLASSIFIED = DataLabel.UNCLASSIFIED


def _verified(**kw: Any) -> DataPolicy:
    base: dict[str, Any] = {
        "status": PolicyStatus.VERIFIED,
        "verified_at": T0,
        "expires_at": T0 + timedelta(days=90),
        "evidence_ref": "doc://policy-review-1",
        "reviewer": "owner",
    }
    base.update(kw)
    return DataPolicy(**base)


UNVERIFIED = DataPolicy(status=PolicyStatus.UNVERIFIED)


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
        "allowed_headers": frozenset({"accept", "x-request-tag", "anthropic-version"}),
        "allowed_labels": frozenset({PUBLIC, INTERNAL}),
        "credential_header": "x-api-key",
        "data_policy": _verified(),
        "max_request_bytes": 4096,
        "max_header_count": 8,
        "max_header_bytes": 256,
        "max_query_bytes": 128,
    }
    base.update(kw)
    return Destination(**base)


def _reason(exc: pytest.ExceptionInfo[EgressRefusedError]) -> str:
    return exc.value.reason


def _req(dest: Destination | None = None, **kw: Any) -> CanonicalRequest:
    base: dict[str, Any] = {"method": "POST", "path": "/v1/messages"}
    base.update(kw)
    return canonicalize(dest or _dest(), **base)


def _refused(dest: Destination | None = None, **kw: Any) -> str:
    with pytest.raises(EgressRefusedError) as exc:
        _req(dest, **kw)
    return _reason(exc)


JSON = "application/json"


def _jbody(text: str) -> bytes:
    """A JSON body holding ``text`` (G06c: a body must be application/json)."""
    return json.dumps({"t": text}).encode()


# ------------------------------------------------------------------ destinations and data policy


def test_a_verified_policy_needs_the_owner_evidence_and_an_expiry() -> None:
    assert _verified().valid_at(NOW)
    for bad in (
        {"reviewer": "someone"},
        {"reviewer": None},
        {"evidence_ref": None},
        {"verified_at": None},
        {"expires_at": None},
        {"expires_at": T0},
        {"verified_at": datetime(2026, 12, 1)},
    ):
        with pytest.raises(ValidationError):
            _verified(**bad)


def test_an_unverified_policy_carries_no_verification() -> None:
    assert not UNVERIFIED.valid_at(NOW)
    with pytest.raises(ValidationError):
        DataPolicy(status=PolicyStatus.UNVERIFIED, reviewer="owner")


def test_a_verified_policy_is_valid_only_inside_its_period() -> None:
    p = _verified()
    assert p.valid_at(T0)
    assert p.valid_at(T0 + timedelta(days=90) - timedelta(microseconds=1))
    assert not p.valid_at(T0 + timedelta(days=90))
    assert not p.valid_at(T0 - timedelta(seconds=1))
    with pytest.raises(ValueError, match="NAIVE_TIME"):
        p.valid_at(datetime(2026, 12, 5))


@pytest.mark.parametrize(
    "bad",
    [
        {"scheme": "http"},
        {"host": "Fake.local.test"},
        {"host": "fake.local.test."},
        {"host": "fake.local.test:443"},
        {"host": "bücher.test"},
        {"host": ""},
        {"host": "-bad.test"},
        {"port": 0},
        {"port": 65536},
        {"allowed_headers": frozenset({"Accept"})},
        {"allowed_headers": frozenset({"x-api-key"})},
        {"allowed_labels": frozenset({PUBLIC, CREDENTIAL})},
        {"allowed_labels": frozenset({UNCLASSIFIED})},
        {"credential_header": "X-Api-Key"},
        {"max_request_bytes": 0},
    ],
)
def test_a_destination_is_registered_in_its_canonical_form(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _dest(**bad)


def test_the_registry_refuses_duplicates_and_unknown_ids() -> None:
    reg = DestinationRegistry()
    reg.register(_dest())
    assert reg.get("fake-model").host == "fake.local.test"
    with pytest.raises(EgressRefusedError) as exc:
        reg.register(_dest())
    assert _reason(exc) == "DESTINATION_EXISTS"
    with pytest.raises(EgressRefusedError) as exc:
        reg.get("other")
    assert _reason(exc) == "UNKNOWN_DESTINATION"


# ------------------------------------------------------------------ the deterministic build


GOLDEN_BODY = '{"k":"ü"}'.encode()


def _golden_request() -> CanonicalRequest:
    return _req(
        query=(("a", "1 2/3"), ("é", "x~y")),
        headers=(("x-request-tag", "t1"), ("Accept", "application/json")),
        body=GOLDEN_BODY,
        content_type="application/json",
    )


def test_the_build_is_exactly_the_canonical_bytes() -> None:
    wire = build_http11(
        _dest(), _golden_request(), Credential("fake-model", "fake-credential-value")
    )
    assert wire == (
        b"POST /v1/messages?a=1%202%2F3&%C3%A9=x~y HTTP/1.1\r\n"
        b"host: fake.local.test:8443\r\n"
        b"x-api-key: fake-credential-value\r\n"
        b"x-request-tag: t1\r\n"
        b"accept: application/json\r\n"
        b"content-type: application/json\r\n"
        b"content-length: 10\r\n"
        b"\r\n" + GOLDEN_BODY
    )


def test_a_bodiless_get_on_port_443_has_no_length_and_no_port() -> None:
    dest = _dest(port=443)
    wire = build_http11(dest, _req(dest, method="GET", path="/v1/files/abc"), None)
    assert wire == b"GET /v1/files/abc HTTP/1.1\r\nhost: fake.local.test\r\n\r\n"


def test_an_empty_post_still_states_its_length() -> None:
    wire = build_http11(_dest(), _req(), None)
    assert wire.endswith(b"content-length: 0\r\n\r\n")


def test_the_same_canonical_request_builds_the_same_bytes() -> None:
    a = _golden_request()
    b = CanonicalRequest.model_validate_json(a.model_dump_json())
    cred = Credential("fake-model", "v")
    assert a == b
    assert build_http11(_dest(), a, cred) == build_http11(_dest(), b, cred)
    assert request_hash(a, KEY) == request_hash(b, KEY)


def test_no_default_header_is_added() -> None:
    wire = build_http11(_dest(), _req(method="GET", path="/v1/messages"), None)
    for name in (b"user-agent", b"accept-encoding", b"connection", b"cookie", b"transfer-encoding"):
        assert name not in wire.lower()


# ------------------------------------------------------------------ credential injection


def test_the_credential_goes_only_to_its_registered_destination() -> None:
    req = _req()
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(), req, Credential("other-destination", "v"))
    assert _reason(exc) == "CREDENTIAL_MISMATCH"
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(credential_header=None), req, Credential("fake-model", "v"))
    assert _reason(exc) == "NO_CREDENTIAL_HEADER"
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(host="other.local.test"), req, Credential("fake-model", "v"))
    assert _reason(exc) == "DESTINATION_MISMATCH"
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(), req, Credential("fake-model", "v\r\nx-evil: 1"))
    assert _reason(exc) == "BAD_CREDENTIAL_VALUE"


def test_the_credential_value_is_not_shown() -> None:
    cred = Credential("fake-model", "very-secret-value")
    assert "very-secret-value" not in repr(cred)
    assert "very-secret-value" not in str(cred)


# ------------------------------------------------------------------ the request hash and the seal


def test_the_request_hash_is_keyed_and_covers_the_body() -> None:
    a = _golden_request()
    b = _req(
        query=a.query,
        headers=a.headers,
        body=b'{"k":"vv"}',
        content_type="application/json",
    )
    assert len(b.body) == len(a.body)
    assert request_hash(a, KEY) != request_hash(b, KEY)
    assert request_hash(a, KEY) != request_hash(a, OTHER_KEY)
    plain = hashlib.sha256(a.canonical_bytes()).hexdigest()
    assert request_hash(a, KEY) != plain
    assert len(request_hash(a, KEY)) == 64
    with pytest.raises(ValueError, match="KEY_TOO_SHORT"):
        request_hash(a, b"short")


def test_the_canonical_form_holds_the_body_only_as_length_and_hash() -> None:
    data = json.loads(_golden_request().canonical_bytes())
    assert data["body"] == {
        "content_type": "application/json",
        "content_encoding": None,
        "length": 10,
        "sha256": hashlib.sha256(GOLDEN_BODY).hexdigest(),
    }


def test_a_tampered_sealed_request_is_refused() -> None:
    sealed = seal(_golden_request(), labels=frozenset({PUBLIC}), action_hash="a" * 64, key=KEY)
    verify_seal(sealed, KEY)
    tampered = sealed.model_copy(
        update={"request": sealed.request.model_copy(update={"body": b"{}"})}
    )
    with pytest.raises(EgressRefusedError) as exc:
        verify_seal(tampered, KEY)
    assert _reason(exc) == "HASH_MISMATCH"
    with pytest.raises(EgressRefusedError) as exc:
        verify_seal(sealed, OTHER_KEY)
    assert _reason(exc) == "HASH_MISMATCH"


# ------------------------------------------------------------------ refusal table: headers


def test_duplicate_header_names_are_refused_whatever_their_case() -> None:
    assert _refused(headers=(("Accept", "a"), ("accept", "b"))) == "DUPLICATE_HEADER"


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("a\r\nx-evil: 1", "HEADER_CRLF"),
        ("a\nb", "HEADER_CRLF"),
        ("a\rb", "HEADER_CRLF"),
        ("a\x00b", "HEADER_CONTROL"),
        ("a\x7fb", "HEADER_CONTROL"),
        ("a\tb", "HEADER_CONTROL"),
        ("\x1b[0m", "HEADER_CONTROL"),
        ("café", "HEADER_NON_ASCII"),
        (" folded", "HEADER_WHITESPACE"),
        ("trailing ", "HEADER_WHITESPACE"),
    ],
)
def test_unsafe_header_values_are_refused(value: str, reason: str) -> None:
    assert _refused(headers=(("accept", value),)) == reason


@pytest.mark.parametrize("name", ["x request", "", "accept:", "accépt", "a\r\nb"])
def test_header_names_are_tokens(name: str) -> None:
    assert _refused(headers=((name, "v"),)) == "BAD_HEADER_NAME"


@pytest.mark.parametrize(
    "name",
    [
        "host",
        "Host",
        "content-length",
        "Transfer-Encoding",
        "content-type",
        "content-encoding",
        "connection",
        "keep-alive",
        "proxy-connection",
        "te",
        "trailer",
        "upgrade",
        "proxy-authorization",
        "proxy-authenticate",
        "cookie",
        "expect",
    ],
)
def test_headers_the_gateway_owns_are_refused(name: str) -> None:
    assert _refused(headers=((name, "v"),)) == "RESERVED_HEADER"


def test_a_header_with_the_credential_name_is_refused() -> None:
    assert _refused(headers=(("X-API-Key", "v"),)) == "CREDENTIAL_HEADER_PRESENT"


def test_headers_outside_the_allow_list_are_refused() -> None:
    assert _refused(headers=(("x-other", "v"),)) == "HEADER_NOT_ALLOWED"


def test_the_body_headers_are_checked_like_any_header() -> None:
    assert _refused(body=b"x", content_type="text/plain\r\nx-evil: 1") == "HEADER_CRLF"
    assert _refused(body=b"x", content_encoding="\x00") == "HEADER_CONTROL"


# ------------------------------------------------------------------ refusal table: method and path


def test_methods_are_upper_case_tokens_from_the_allow_list() -> None:
    assert _refused(method="post") == "BAD_METHOD"
    assert _refused(method="PO ST") == "BAD_METHOD"
    assert _refused(method="PUT") == "METHOD_NOT_ALLOWED"


@pytest.mark.parametrize("method", ["CONNECT", "TRACE"])
def test_connect_and_trace_are_refused_even_when_registered(method: str) -> None:
    dest = _dest(allowed_methods=frozenset({method, "POST"}))
    assert _refused(dest, method=method) == "METHOD_FORBIDDEN"


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("v1/messages", "BAD_PATH"),
        ("/v1/messages?x=1", "BAD_PATH"),
        ("/v1/messages#frag", "BAD_PATH"),
        ("/v1/files/a b", "BAD_PATH"),
        ("/v1/files/a\\b", "BAD_PATH"),
        ("/v1/files/café", "BAD_PATH"),
        ("/v1/files/a%2fb", "AMBIGUOUS_ENCODING"),
        ("/v1/files/a%e2%82", "AMBIGUOUS_ENCODING"),
        ("/v1/files/a%G1", "BAD_PERCENT"),
        ("/v1/files/a%2", "BAD_PERCENT"),
        ("/v1/files/a/../b", "AMBIGUOUS_PATH"),
        ("/v1/files/./b", "AMBIGUOUS_PATH"),
        ("/v1/files/a/..", "AMBIGUOUS_PATH"),
        ("/v1/files//b", "AMBIGUOUS_PATH"),
        ("/v1/files/%2E%2E/b", "AMBIGUOUS_PATH"),
        ("/v1/files/a%2Fb", "AMBIGUOUS_PATH"),
        ("/v1/files/a%5Cb", "AMBIGUOUS_PATH"),
        ("/v1/files/a%25b", "AMBIGUOUS_PATH"),
        ("/v1/files/%41bc", "AMBIGUOUS_PATH"),
        ("/v1/messages/x", "PATH_NOT_ALLOWED"),
        ("/v1/filesX/a", "PATH_NOT_ALLOWED"),
        ("/v1/files", "PATH_NOT_ALLOWED"),
        ("/v2/messages", "PATH_NOT_ALLOWED"),
    ],
)
def test_the_path_refusals(path: str, reason: str) -> None:
    assert _refused(path=path, method="GET") == reason


def test_ambiguous_paths_are_refused_at_every_destination() -> None:
    # G06c (P121 LOW): the strict path grammar always applies; no destination may
    # register ``allow_ambiguous_path=True`` and every percent escape is refused.
    with pytest.raises(ValidationError, match="AMBIGUOUS_PATH_NOT_ALLOWED"):
        _dest(allow_ambiguous_path=True)
    for path in ("/v1/files/a/../b", "/v1/files//b", "/v1/files/a%2Fb", "/v1/files/%41"):
        assert _refused(method="GET", path=path) == "AMBIGUOUS_PATH"
    assert _refused(method="GET", path="/v1/files/a%2fb") == "AMBIGUOUS_ENCODING"
    assert _refused(method="GET", path="/v1/files/a%E2%82%AC") == "AMBIGUOUS_PATH"


# ------------------------------------------------------------------ refusal table: sizes


def test_the_size_limits() -> None:
    small = _dest(max_header_count=1)
    headers = (("accept", "a"), ("x-request-tag", "b"))
    assert _refused(small, headers=headers) == "TOO_MANY_HEADERS"
    assert _refused(headers=(("accept", "a" * 300),)) == "HEADER_TOO_LARGE"
    assert _refused(query=(("q", "v" * 200),)) == "QUERY_TOO_LONG"
    assert _refused(body=_jbody("x" * 5000), content_type=JSON) == "REQUEST_TOO_LARGE"
    big = _req(_dest(max_request_bytes=100_000), body=_jbody("x" * 5000), content_type=JSON)
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(), big, None)
    assert _reason(exc) == "REQUEST_TOO_LARGE"


def test_a_directly_built_request_is_checked_again_at_build_time() -> None:
    bad = _req().model_copy(update={"headers": (("accept", "a\r\nx-evil: 1"),)})
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(), bad, None)
    assert _reason(exc) == "HEADER_CRLF"
    moved = _req().model_copy(update={"port": 9443})
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(_dest(), moved, None)
    assert _reason(exc) == "DESTINATION_MISMATCH"


# ------------------------------------------------------------------ property: header combinations


NAMES = ("accept", "x-request-tag", "anthropic-version")


@pytest.mark.parametrize("seed", range(30))
def test_random_header_combinations(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    dest = _dest()
    for _ in range(40):
        picked = [rng.choice(NAMES) for _ in range(rng.randrange(0, 4))]
        cased = [n.upper() if rng.random() < 0.3 else n for n in picked]
        values = [
            "".join(rng.choice("abc-/;= 09") for _ in range(rng.randrange(1, 12))) for _ in picked
        ]
        headers = tuple(zip(cased, values, strict=True))
        lowered = [n.lower() for n in cased]
        expected = None  # the rules run header by header, in order
        for i, (name, value) in enumerate(zip(lowered, values, strict=True)):
            if name in lowered[:i]:
                expected = "DUPLICATE_HEADER"
            elif value != value.strip():
                expected = "HEADER_WHITESPACE"
            if expected is not None:
                break
        if expected is not None:
            assert _refused(dest, headers=headers) == expected
            continue
        req = _req(dest, headers=headers)
        assert req.headers == tuple(zip(lowered, values, strict=True))
        wire = build_http11(dest, req, None)
        assert wire == build_http11(
            dest, CanonicalRequest.model_validate_json(req.model_dump_json()), None
        )
        lines = wire.split(b"\r\n")
        sent = [ln.split(b": ", 1)[0].decode() for ln in lines[2:] if ln and b": " in ln]
        assert [s for s in sent if s in NAMES] == lowered


# ------------------------------------------------------------------ EgressCheck (C2 5.2)


def _sealed(
    labels: frozenset[DataLabel], req: CanonicalRequest | None = None, action_hash: str = "a" * 64
) -> Any:
    return seal(req or _golden_request(), labels=labels, action_hash=action_hash, key=KEY)


def _check(
    dest: Destination | None = None,
    labels: frozenset[DataLabel] = frozenset({PUBLIC}),
    **kw: Any,
) -> Destination:
    reg = DestinationRegistry()
    reg.register(dest or _dest())
    sealed = kw.pop("sealed", None) or _sealed(labels)
    args: dict[str, Any] = {
        "key": KEY,
        "now": NOW,
        "content_refs": frozenset({"mem-1"}),
        "denylist": frozenset(),
        "access_epoch": 4,
        "current_access_epoch": 4,
        "approval": None,
    }
    args.update(kw)
    return egress_check(reg, sealed, **args)


def _check_refused(dest: Destination | None = None, **kw: Any) -> str:
    with pytest.raises(EgressRefusedError) as exc:
        _check(dest, **kw)
    return _reason(exc)


def test_a_clean_request_passes_the_check() -> None:
    assert _check(labels=frozenset({PUBLIC, INTERNAL})).destination_id == "fake-model"


def test_an_unverified_destination_takes_only_public_content() -> None:
    dest = _dest(data_policy=UNVERIFIED)
    assert _check(dest, labels=frozenset({PUBLIC})).destination_id == "fake-model"
    assert _check_refused(dest, labels=frozenset({PUBLIC, INTERNAL})) == "UNVERIFIED_DESTINATION"


def test_an_expired_policy_is_refused() -> None:
    assert _check_refused(now=T0 + timedelta(days=90)) == "DATA_POLICY_EXPIRED"
    assert _check_refused(now=datetime(2026, 12, 5)) == "NAIVE_TIME"


def test_labels_must_be_allowed_by_the_destination() -> None:
    assert _check_refused(labels=frozenset({PUBLIC, CONFIDENTIAL})) == "LABEL_NOT_ALLOWED"
    assert _check_refused(labels=frozenset({PERSONAL})) == "LABEL_NOT_ALLOWED"
    assert _check_refused(labels=frozenset()) == "UNLABELLED"


def test_credential_content_is_never_sent() -> None:
    assert _check_refused(labels=frozenset({PUBLIC, CREDENTIAL})) == "CREDENTIAL_CONTENT"


def test_unclassified_content_counts_as_confidential_and_never_goes_to_the_cloud() -> None:
    wide = frozenset({PUBLIC, INTERNAL, CONFIDENTIAL})
    local = _dest(allowed_labels=wide)
    assert _check(local, labels=frozenset({UNCLASSIFIED})).destination_id == "fake-model"
    assert _check_refused(labels=frozenset({UNCLASSIFIED})) == "LABEL_NOT_ALLOWED"
    cloud = _dest(allowed_labels=wide, deployment=Deployment.CLOUD)
    assert _check_refused(cloud, labels=frozenset({UNCLASSIFIED})) == "UNCLASSIFIED_TO_CLOUD"


def test_deleted_content_and_a_stale_access_epoch_are_refused() -> None:
    assert _check_refused(denylist=frozenset({"mem-1"})) == "DELETED_CONTENT"
    assert _check_refused(access_epoch=3) == "STALE_ACCESS_EPOCH"


def test_an_approval_must_match_the_action_and_the_request() -> None:
    sealed = _sealed(frozenset({PUBLIC}))
    good = Approval(action_hash=sealed.action_hash, request_hash=sealed.request_hash)
    assert _check(sealed=sealed, approval=good).destination_id == "fake-model"
    other_req = Approval(action_hash=sealed.action_hash, request_hash="0" * 64)
    assert _check_refused(sealed=sealed, approval=other_req) == "APPROVAL_MISMATCH"
    other_act = Approval(action_hash="b" * 64, request_hash=sealed.request_hash)
    assert _check_refused(sealed=sealed, approval=other_act) == "APPROVAL_MISMATCH"


def test_the_check_verifies_the_seal_and_the_destination() -> None:
    sealed = _sealed(frozenset({PUBLIC}))
    tampered = sealed.model_copy(
        update={"request": sealed.request.model_copy(update={"body": b"{}"})}
    )
    assert _check_refused(sealed=tampered) == "HASH_MISMATCH"
    reg_other = _dest(destination_id="other-dest")
    assert _check_refused(reg_other) == "UNKNOWN_DESTINATION"
    assert _check_refused(_dest(port=9443)) == "DESTINATION_MISMATCH"


def test_the_check_applies_the_destination_rules_again() -> None:
    narrow = _dest(allowed_headers=frozenset({"accept"}))
    assert _check_refused(narrow) == "HEADER_NOT_ALLOWED"
    assert _check_refused(_dest(allowed_paths=("/v2/messages",))) == "PATH_NOT_ALLOWED"


# ------------------------------------------------------------------ Final Egress Inspector


CANARY = "CANARY-7f3a91c2"
SECRET = "hunter2-known-secret"  # noqa: S105 - a fake known secret for the inspector


def _inspector() -> FinalEgressInspector:
    return FinalEgressInspector(
        canaries=(CANARY,),
        fingerprint_key=KEY,
        fingerprints=frozenset({fingerprint(SECRET, KEY)}),
    )


def _found(req: CanonicalRequest) -> EgressRefusedError:
    with pytest.raises(EgressRefusedError) as exc:
        _inspector().inspect(req)
    return exc.value


def _raw(dest: Destination, **kw: Any) -> CanonicalRequest:
    """A CanonicalRequest made directly, without the structural checks: the inspector
    is a supplement and must find what it looks for even in a request the structural
    rules would refuse (G06c: percent escapes in the path are refused there)."""
    base: dict[str, Any] = {
        "destination_id": dest.destination_id,
        "scheme": dest.scheme,
        "host": dest.host,
        "port": dest.port,
        "method": "GET",
        "path": "/v1/messages",
    }
    base.update(kw)
    return CanonicalRequest(**base)


def _loose() -> Destination:
    return _dest(
        max_header_bytes=4096,
        max_query_bytes=4096,
        allowed_headers=frozenset({"accept", "x-request-tag", "anthropic-version"}),
    )


def test_a_clean_request_passes_the_inspector() -> None:
    req = _req(
        query=(("a", "1"),),
        headers=(("accept", "application/json"), ("anthropic-version", "2023-06-01")),
        body=json.dumps(
            {"messages": [{"role": "user", "content": "Summarise the notes, please."}]}
        ).encode(),
        content_type="application/json",
    )
    _inspector().inspect(req)


def test_canaries_are_found_in_every_part_of_the_request() -> None:
    d = _loose()
    cases = {
        "url": _req(d, method="GET", path=f"/v1/files/{CANARY}"),
        "query": _req(d, query=(("q", f"x{CANARY}y"),)),
        "header": _req(d, headers=(("x-request-tag", CANARY),)),
        "body": _req(d, body=_jbody(f"text {CANARY} text"), content_type=JSON),
    }
    key_case = _req(d, query=((CANARY, "v"),))
    for where, req in cases.items():
        assert _found(req).reason == f"INSPECT:CANARY:{where}"
    assert _found(key_case).reason == "INSPECT:CANARY:query"


def test_a_percent_encoded_canary_in_the_path_is_found() -> None:
    req = _raw(_loose(), path="/v1/files/%43ANARY-7f3a91c2")
    assert _found(req).reason == "INSPECT:CANARY:url"


def test_a_json_escaped_canary_in_the_body_is_found() -> None:
    body = b'{"t": "\\u0043\\u0041NARY-7f3a91c2"}'
    assert CANARY.encode() not in body
    req = _req(_loose(), body=body, content_type="application/json")
    assert _found(req).reason == "INSPECT:CANARY:body"


def test_known_secrets_are_found_by_their_keyed_fingerprint() -> None:
    body = json.dumps({"note": f"the value {SECRET} again"}).encode()
    req = _req(_loose(), body=body, content_type=JSON)
    assert _found(req).reason == "INSPECT:FINGERPRINT:body"
    assert fingerprint(SECRET, KEY) != fingerprint(SECRET, OTHER_KEY)
    assert SECRET not in fingerprint(SECRET, KEY)


@pytest.mark.parametrize(
    "value",
    [
        "sk-ant-" + "a1" * 12,
        "AK" + "IA" + "B" * 16,
        "-----BEGIN " + "RSA PRIVATE KEY-----",
        "gh" + "p_" + "c" * 36,
        "xo" + "xb-" + "1234567890-abc",
        "sk-" + "Z9" * 20,
        "eyJ" + "a" * 12 + "." + "b" * 12 + "." + "c" * 12,
    ],
    # Named ids: the values look like credentials and must not appear in test ids or logs.
    ids=["anthropic", "aws", "private-key", "github", "slack", "openai", "jwt"],
)
def test_credential_shapes_are_found(value: str) -> None:
    req = _req(_loose(), body=_jbody(f"x {value} y"), content_type=JSON)
    assert _found(req).reason == "INSPECT:CREDENTIAL_PATTERN:body"


def test_long_random_tokens_are_found_in_url_query_and_headers_only() -> None:
    rng = random.Random(1)  # noqa: S311 - a reproducible test sequence, not a secret
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    token = "".join(rng.choice(alphabet) for _ in range(40))
    d = _loose()
    assert (
        _found(_req(d, headers=(("x-request-tag", token),))).reason == "INSPECT:HIGH_ENTROPY:header"
    )
    assert _found(_req(d, query=(("t", token),))).reason == "INSPECT:HIGH_ENTROPY:query"
    _inspector().inspect(_req(d, body=_jbody(token), content_type=JSON))
    _inspector().inspect(_req(d, headers=(("x-request-tag", "a" * 40),)))


def test_the_refusal_never_carries_what_it_found() -> None:
    for req in (
        _req(_loose(), headers=(("x-request-tag", CANARY),)),
        _req(_loose(), body=_jbody(SECRET), content_type=JSON),
    ):
        err = _found(req)
        text = str(err) + repr(err) + repr(err.args) + err.reason
        assert CANARY not in text
        assert SECRET not in text


def test_inspector_configuration_is_checked() -> None:
    with pytest.raises(ValueError, match="CANARY_TOO_SHORT"):
        FinalEgressInspector(canaries=("short",), fingerprint_key=KEY, fingerprints=frozenset())
    with pytest.raises(ValueError, match="KEY_TOO_SHORT"):
        FinalEgressInspector(canaries=(), fingerprint_key=b"x", fingerprints=frozenset())


@pytest.mark.parametrize("seed", range(30))
def test_registered_canaries_are_always_found(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    d = _loose()
    for _ in range(20):
        where = rng.choice(("url", "query-key", "query-value", "header", "body", "json"))
        pad = "".join(rng.choice("abcxyz019") for _ in range(rng.randrange(0, 6)))
        if where == "url":
            enc = "".join(f"%{ord(c):02X}" if rng.random() < 0.4 else c for c in CANARY)
            req = _raw(d, path=f"/v1/files/{pad}{enc}")
            expected = "url"
        elif where == "query-key":
            req, expected = _req(d, query=((pad + CANARY, "v"),)), "query"
        elif where == "query-value":
            req, expected = _req(d, query=(("k", CANARY + pad),)), "query"
        elif where == "header":
            req, expected = _req(d, headers=(("accept", pad + CANARY),)), "header"
        elif where == "body":
            req, expected = _req(d, body=_jbody(pad + CANARY + pad), content_type=JSON), "body"
        else:
            esc = "".join(f"\\u{ord(c):04x}" if rng.random() < 0.5 else c for c in CANARY)
            body = ('{"m": ["' + pad + esc + '"]}').encode()
            req, expected = _req(d, body=body, content_type="application/json"), "body"
        assert _found(req).reason == f"INSPECT:CANARY:{expected}"


# ------------------------------------------------------------------ package isolation


FORBIDDEN_FOR_EGRESS = (
    "agent_core",
    "agent_core_cli",
    "agent_core_broker",
    "agent_core_supervisor",
    "socket",
    "_socket",
    "ssl",
    "http",
    "urllib",
    "requests",
    "httpx",
    "aiohttp",
    "asyncio",
    "socketserver",
    "subprocess",
    "_posixsubprocess",
    "multiprocessing",
    "pty",
    "ctypes",
    "sqlite3",
    "anthropic",
    "openai",
)


def _egress_config(tmp_path: Path) -> Path:
    forbidden = ", ".join(f'"{m}"' for m in FORBIDDEN_FOR_EGRESS)
    config = tmp_path / "egress-contracts.toml"
    config.write_text(
        "[tool.importlinter]\n"
        'root_packages = ["agent_core_egress"]\n'
        "include_external_packages = true\n\n"
        "[[tool.importlinter.contracts]]\n"
        'id = "egress-isolation"\n'
        'name = "G05: agent_core_egress uses only itself, pydantic and the standard library"\n'
        'type = "forbidden"\n'
        'source_modules = ["agent_core_egress"]\n'
        f"forbidden_modules = [{forbidden}]\n"
    )
    return config


def _lint(config: Path, src: Path) -> subprocess.CompletedProcess[str]:
    lint = Path(sys.executable).parent / "lint-imports"
    return subprocess.run(
        [str(lint), "--config", str(config), "--no-cache"],
        cwd=config.parent,
        env={"PYTHONPATH": str(src), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def test_the_egress_package_imports_no_network_core_or_process_module(tmp_path: Path) -> None:
    result = _lint(_egress_config(tmp_path), REPO_ROOT / "src")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 broken" in result.stdout


@pytest.mark.parametrize("statement", ["import socket", "from agent_core.types import model"])
def test_a_planted_import_breaks_the_egress_contract(tmp_path: Path, statement: str) -> None:
    src = tmp_path / "src"
    shutil.copytree(
        REPO_ROOT / "src" / "agent_core_egress",
        src / "agent_core_egress",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    target = src / "agent_core_egress" / "inspector.py"
    target.write_text(target.read_text() + f"\n{statement}  # planted\n")
    result = _lint(_egress_config(tmp_path), src)
    assert result.returncode != 0
    assert "broken" in result.stdout


def test_no_other_package_imports_the_egress_package() -> None:
    found = []
    for package in ("agent_core", "agent_core_cli", "agent_core_broker", "agent_core_supervisor"):
        for path in (REPO_ROOT / "src" / package).rglob("*.py"):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                if any(n.split(".")[0] == "agent_core_egress" for n in names):
                    found.append(str(path))
    assert found == []
