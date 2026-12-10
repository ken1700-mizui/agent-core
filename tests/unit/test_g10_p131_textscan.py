"""G10 C-2, C-3 (pre-3a): P131 #2 and #3, the shared text rules of G05 and G08.

docs/reviews/G10_P131_FIXES.md.

#2 A lone surrogate in a JSON string made G05's ``inspect`` raise
   ``UnicodeEncodeError`` (a window hashed with strict UTF-8). G05 now reads it as
   G08 does (``surrogatepass``): the only refusal of ``inspect`` is
   ``EgressRefusedError``.
#3 A base64 text with characters glued in front, or broken by a line break, was not
   decoded: ``base64_texts`` now reads each run under each alphabet, from each of the
   four places a base64 text can start at, and also with the white space taken out.
   The tests of P131's surviving mutants P04, P05 and P06 are at the end.

Synthetic data only: the values are built here and never printed.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

import pytest

from agent_core.safety import sag_checks as sag
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    Profile,
    SagAuditFacts,
    SagLimits,
    StoreRequest,
    Target,
    check_store,
)
from agent_core_egress import inspector as g05i
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.request import CanonicalRequest
from agent_core_textscan import text as shared

SCAN_KEY = b"s" * 32
AUDIT_KEY = b"a" * 32
G05_KEY = b"k" * 32
JSON_TYPE = "application/json"
ZWSP = chr(0x200B)
HIGH = chr(0xD800)  # a lone high surrogate
LOW = chr(0xDFFF)  # a lone low surrogate
LINE_SEP = chr(0x2028)
NBSP = chr(0x00A0)


def _b64(seed: str, n: int, alt: bytes = b"xy") -> str:
    raw = hashlib.sha512(seed.encode()).digest() + hashlib.sha512((seed + "2").encode()).digest()
    return base64.b64encode(raw, altchars=alt).decode().rstrip("=")[:n]


CANARY = "SYNTHCANARY" + _b64("g10-canary", 6).upper()
SECRET = "Q" + _b64("g10-secret", 19)  # 20 characters, no separator
SHAPE = "s" + "k-" + "an" + "t-" + _b64("g10-shape", 40)  # a credential's shape
VALUES = {"canary": (CANARY, "CANARY"), "secret": (SECRET, "FINGERPRINT")}
SHAPED = {**VALUES, "shape": (SHAPE, "CREDENTIAL_PATTERN")}
G08_RULE = {"CANARY": "CANARY", "FINGERPRINT": "FINGERPRINT", "CREDENTIAL_PATTERN": "PATTERN"}
RECORD_KEYS = frozenset({"run_id", "path", "hash", "event", "count", "ok", "note", "key"})


def _enc(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


def _url(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def _scanner(*more: str) -> CredentialScanner:
    fps = frozenset(sag.fingerprint(s, SCAN_KEY) for s in (SECRET, *more))
    return CredentialScanner(scan_key=SCAN_KEY, fingerprints=fps, canaries=(CANARY,))


def _inspector(*more: str) -> FinalEgressInspector:
    fps = frozenset(g05i.fingerprint(s, G05_KEY) for s in (SECRET, *more))
    return FinalEgressInspector(canaries=(CANARY,), fingerprint_key=G05_KEY, fingerprints=fps)


def _raw(**kw: Any) -> CanonicalRequest:
    base: dict[str, Any] = {
        "destination_id": "fake-model",
        "scheme": "https",
        "host": "fake.local.test",
        "port": 8443,
        "method": "POST",
        "path": "/v1/messages",
        "content_type": JSON_TYPE,
    }
    base.update(kw)
    return CanonicalRequest(**base)


def _g05(req: CanonicalRequest, *more: str) -> str | None:
    try:
        _inspector(*more).inspect(req)
    except EgressRefusedError as exc:
        return exc.reason
    return None


def _g05_body(body: bytes, *more: str) -> str | None:
    return _g05(_raw(body=body), *more)


def _jbody(text: str) -> bytes:
    return json.dumps({"t": text}).encode()


def _found(data: bytes, *more: str) -> set[tuple[str, str]]:
    return {(f.rule, f.view) for f in _scanner(*more).scan(data, AUDIT_KEY)}


def _rules(data: bytes) -> set[str]:
    return {rule for rule, _ in _found(data)}


def _facts(data: bytes) -> SagAuditFacts:
    limits = SagLimits(
        max_bytes={t: 1 << 20 for t in Target},
        max_retention_days={t: 30 for t in Target},
        record_keys=RECORD_KEYS,
        max_record_bytes=512,
    )
    req = StoreRequest(
        target=Target.ARTIFACT,
        form=Form.BODY,
        data=data,
        labels=frozenset({Label.PUBLIC}),
        encryption_key_id="kms-1",
        lineage_ref="lineage-1",
        retention_days=1,
        profile=Profile.STANDARD,
    )
    return check_store(req, scanner=_scanner(), limits=limits, audit_key=AUDIT_KEY)


def _both(text: str, kind: str) -> None:
    """G05 refuses the JSON body for ``kind``; G08 finds it in a base64 view, in the
    JSON text and in the text as it is."""
    assert _g05_body(_jbody(text)) == f"INSPECT:{kind}:body"
    assert (G08_RULE[kind], "json_base64") in _found(_jbody(text))
    assert (G08_RULE[kind], "base64") in _found(text.encode())


def _pct(s: str) -> str:
    return "".join(f"%{b:02X}" for b in s.encode())


# ================================================================== #2 a lone surrogate


def _escaped(text: str) -> bytes:
    """A JSON body whose string holds ``text`` (a lone surrogate as ``\\udXXX``)."""
    return json.dumps({"t": text}, ensure_ascii=True).encode()


@pytest.mark.parametrize(
    "text",
    [HIGH + "A" * 20, "B" * 20 + LOW, "a" + HIGH + "b" * 30 + LOW + "c", HIGH, LOW + HIGH],
    ids=["high-then-20", "20-then-low", "both-inside", "alone", "low-high"],
)
def test_p131_a_lone_surrogate_in_a_json_string_does_not_make_inspect_raise(text: str) -> None:
    """P131 #2: these raised ``UnicodeEncodeError`` (a 20-character secret is registered)."""
    body = _escaped(text)
    assert b"\\ud" in body
    assert _g05_body(body) is None
    assert _rules(body) == set()  # G08 reads the same text the same way


@pytest.mark.parametrize("surrogate", [HIGH, LOW])
@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("name", list(VALUES))
def test_what_stands_next_to_a_lone_surrogate_is_still_found(
    name: str, before: bool, surrogate: str
) -> None:
    value, kind = VALUES[name]
    text = surrogate + value if before else value + surrogate
    assert _g05_body(_escaped(text)) == f"INSPECT:{kind}:body"
    assert G08_RULE[kind] in _rules(_escaped(text))


def test_a_lone_surrogate_in_the_other_fields_does_not_raise_either() -> None:
    text = HIGH + "A" * 20
    for req in (
        _raw(body=b"{}", query=(("q", text),)),
        _raw(body=b"{}", headers=(("x-note", text),)),
        _raw(body=_escaped(text), content_type="text/plain"),
    ):
        assert _g05(req) is None
    assert _g05(_raw(body=b"{}", query=(("q", SECRET + LOW),))) == "INSPECT:FINGERPRINT:query"


def test_a_secret_holding_a_lone_surrogate_is_registered_and_found_by_both() -> None:
    """The registration reads the text as the window does, in G05 as in G08."""
    odd = SECRET[:10] + HIGH + SECRET[10:]
    body = _escaped("note " + odd + " end")
    assert _g05_body(body, odd) == "INSPECT:FINGERPRINT:body"
    assert ("FINGERPRINT", "json_raw") in _found(body, odd)
    assert g05i.fingerprint(odd, G05_KEY) != g05i.fingerprint(SECRET, G05_KEY)
    length, digest = g05i.fingerprint(odd, G05_KEY).split(":")
    assert (int(length), len(digest)) == (21, 64)


def test_inspect_raises_nothing_but_its_refusal_on_odd_strings() -> None:
    pieces = [HIGH, LOW, "A" * 7, SECRET[:9], "\x00", "é", "%ED%A0%80", "\\ud800", "&#xD800;"]
    for i, first in enumerate(pieces):
        for second in pieces[i:]:
            for text in (first + second, second + first, first + second + first):
                body = _escaped(text)
                assert _g05_body(body) in (None, "INSPECT:DOUBLE_ENCODING:body")
                assert _g05(_raw(body=b"{}", query=(("q", text),))) in (
                    None,
                    "INSPECT:DOUBLE_ENCODING:query",
                )


# ================================================================== #3 base64 after a prefix

PREFIXES = {
    "none": "",
    "space": "x ",
    "equals": "token=",
    "basic": "Basic ",
    "url-path": "https://h.test/files/",
    "slash-letter": "/a",
    "1-letter": "Z",
    "2-letters": "Zq",
    "3-letters": "Zqx",
    "4-letters": "abcd",
    "5-letters": "abcde",
    "7-letters": "abcdefg",
    "underscore-word": "key_",
    "hyphen-word": "id-",
    "plus": "a+",
}


@pytest.mark.parametrize("prefix", list(PREFIXES.values()), ids=list(PREFIXES))
@pytest.mark.parametrize("name", list(SHAPED))
def test_p131_base64_with_characters_in_front_is_decoded(name: str, prefix: str) -> None:
    """P131 #3's table: canary, registered secret and credential shape, each prefix."""
    value, kind = SHAPED[name]
    _both(prefix + _enc(value), kind)


@pytest.mark.parametrize("prefix", list(PREFIXES.values()), ids=list(PREFIXES))
@pytest.mark.parametrize("name", list(VALUES))
def test_url_safe_base64_with_characters_in_front_is_decoded(name: str, prefix: str) -> None:
    value, kind = VALUES[name]
    encoded = _url("~~?" + value + "~~>")
    assert "-" in encoded
    assert "_" in encoded  # the URL-safe alphabet is needed to read it
    _both(prefix + encoded, kind)


@pytest.mark.parametrize("name", list(VALUES))
def test_base64_with_characters_behind_is_decoded(name: str) -> None:
    """A whole number of 4-character groups, then letters: the groups are still read."""
    value, kind = VALUES[name]
    encoded = _enc(value + "!" * (-len(value) % 3))
    assert "=" not in encoded
    _both(encoded + "tail", kind)
    _both("Zq" + encoded + "tail", kind)


@pytest.mark.parametrize("lead", range(9))
def test_each_start_of_a_run_is_tried(lead: int) -> None:
    text = "Z" * lead + _enc("plain words, synthetic")
    assert any("plain words, synthetic" in t for t in shared.base64_texts(text))


def test_the_shortest_text_that_can_be_found_is_given_after_a_prefix() -> None:
    """A piece between bytes that are not text is given from 8 characters on: the
    shortest canary and the shortest registered secret."""
    assert shared.MIN_BASE64_TEXT == 8
    assert g05i.MIN_CANARY_CHARS >= shared.MIN_BASE64_TEXT
    assert sag.MIN_CANARY_CHARS >= shared.MIN_BASE64_TEXT
    assert shared.MIN_SECRET_CHARS >= shared.MIN_BASE64_TEXT
    for lead in ("Z", "Zq", "abcd", "abcde"):
        texts = list(shared.base64_texts(lead + _enc("Ab3dEf7h")))
        assert "Ab3dEf7h" in texts or any(t.endswith("Ab3dEf7h") for t in texts)
    edge = base64.b64encode(b"\xff" + b"Ab3dEf7h" + b"\xff").decode()
    assert "Ab3dEf7h" in list(shared.base64_texts("v=" + edge))  # exactly 8 characters
    under = base64.b64encode(b"\xff" + b"Ab3dEf7" + b"\xff").decode()
    assert "Ab3dEf7" not in list(shared.base64_texts("v=" + under))
    short = FinalEgressInspector(
        canaries=("Ab3dEf7h",), fingerprint_key=G05_KEY, fingerprints=frozenset()
    )
    with pytest.raises(EgressRefusedError, match="INSPECT:CANARY:body"):
        short.inspect(_raw(body=_jbody("abcd" + _enc("Ab3dEf7h"))))


def test_a_reading_that_is_all_text_is_given_whole() -> None:
    """As before G10: a text holding U+FFFD itself is not cut at it."""
    odd = "left " + chr(0xFFFD) + " right"
    assert odd in list(shared.base64_texts("v=" + _enc(odd)))


def test_bytes_that_are_not_text_are_not_dropped_out_of_a_value() -> None:
    """A canary with a byte that is not UTF-8 in its middle is not the canary: the
    two halves are not glued together."""
    raw = CANARY[:6].encode() + b"\xff" + CANARY[6:].encode()
    texts = list(shared.base64_texts("v=" + base64.b64encode(raw).decode()))
    assert CANARY[6:] in texts
    assert all(CANARY not in t for t in texts)


def test_a_run_of_both_alphabets_is_read_under_each() -> None:
    """Before G10 a run with ``/`` and ``-`` was "two alphabets: not base64"."""
    standard, url = _enc("???>>> standard"), _url("???>>> url-safe")
    assert "/" in standard
    assert "-" in url
    texts = list(shared.base64_texts("files/" + url + " and id-" + standard))
    assert any("???>>> url-safe" in t for t in texts)
    assert any("???>>> standard" in t for t in texts)


# ================================================================== #3 base64 broken by white space


@pytest.mark.parametrize("name", list(SHAPED))
def test_p131_base64_broken_by_a_line_break_is_decoded_at_every_place(name: str) -> None:
    value, kind = SHAPED[name]
    encoded = _enc(value)
    for at in range(1, len(encoded.rstrip("="))):
        _both(encoded[:at] + "\n" + encoded[at:], kind)


@pytest.mark.parametrize("gap", ["\n", "\r\n", "\n    ", " ", "\t", "\n\n", LINE_SEP, NBSP])
@pytest.mark.parametrize("name", list(VALUES))
def test_base64_broken_by_white_space_is_decoded(name: str, gap: str) -> None:
    value, kind = VALUES[name]
    encoded = _enc(value)
    for width in (4, 5, 8):
        lines = [encoded[i : i + width] for i in range(0, len(encoded), width)]
        _both(gap.join(lines), kind)
        _both("data:" + gap.join(lines), kind)


@pytest.mark.parametrize("name", list(VALUES))
def test_mime_wrapped_base64_is_decoded(name: str) -> None:
    value, kind = VALUES[name]
    wrapped = base64.encodebytes(("synthetic filler text. " * 5 + value + " end").encode()).decode()
    assert wrapped.count("\n") >= 3
    _both(wrapped, kind)
    _both("Content-Transfer-Encoding: base64\n\n" + wrapped, kind)


@pytest.mark.parametrize("name", list(VALUES))
def test_a_prefix_and_a_line_break_together(name: str) -> None:
    value, kind = VALUES[name]
    encoded = _enc(value)
    _both("Zq" + encoded[:8] + "\n" + encoded[8:], kind)
    _both("abcde\n" + encoded[:9] + "\r\n" + encoded[9:], kind)


def test_a_run_that_ends_in_white_space_keeps_its_own_reading() -> None:
    """The text as written is read too: gluing the next word on must not spoil a run
    that stands alone (its last group would be read with the next word's letters)."""
    for value, kind in VALUES.values():
        odd = value if len(value) % 3 else value + "!"
        encoded = _enc(odd).rstrip("=")  # an unpadded last group
        assert len(encoded) % 4 != 0
        _both(encoded + " following words", kind)
        _both(encoded + "\nfollowing", kind)


# ================================================================== #3 what must not change


PLAIN = [
    "plain words only, in a sentence of several words.",
    "see https://h.test/files/2026-12-10/index.html for the listing of the run",
    "run 6f1d1c2e-5b7a-4c1e-9f0a-2b3c4d5e6f70 finished: configuration_default",
    "line one of the note\nline two of the note\nline three of the note",
    "a_snake_case_name and some-words-with-hyphens, then/a/short/path",
]
# Long tokens: G08 measures them as written (ENTROPY, before G10 too); no new reading.
LONG = [
    "see https://h.test/files/report-2026-12-10_final/index.html for the listing",
    "The_quick_brown_fox_jumps_over_the_lazy_dog and then-some-more-words-with-hyphens",
]


@pytest.mark.parametrize("text", PLAIN)
def test_plain_text_is_still_taken_by_both(text: str) -> None:
    assert _g05_body(_jbody(text)) is None
    assert _found(text.encode()) == set()
    assert _found(_jbody(text)) == set()
    assert _facts(text.encode()).allowed


@pytest.mark.parametrize("text", LONG)
def test_a_long_token_gets_no_finding_from_the_new_readings(text: str) -> None:
    assert _g05_body(_jbody(text)) is None
    assert _found(text.encode()) == {("ENTROPY", "raw")}
    assert {v for _, v in _found(_jbody(text))} == {"raw", "json_raw"}


def test_harmless_base64_is_still_taken() -> None:
    for text in ("harmless synthetic words", "Zq" * 40, "line\nbreaks\nin harmless text"):
        for form in (_enc(text), "Zq" + _enc(text), base64.encodebytes(text.encode()).decode()):
            assert _g05_body(_jbody(form)) is None
            assert not {v for _, v in _found(form.encode())} & {"base64"}


def test_a_decoded_run_is_not_measured_for_entropy() -> None:
    """G08c: the run was measured as written. The new readings add no ENTROPY finding."""
    noise = base64.b64encode(bytes(range(200, 256))).decode()
    for text in (f"blob {noise}", "Zq" + noise, noise[:20] + "\n" + noise[20:]):
        assert all(v != "base64" for _, v in _found(text.encode()))
        assert all(r != "ENTROPY" or v != "base64" for r, v in _found(text.encode()))


def test_the_readings_of_a_text_are_bounded() -> None:
    """At most eight readings of a run (two alphabets, four starts), twice (as written
    and without white space): the cost stays in proportion to the text."""
    text = "Zq" + _enc("synthetic " * 400) + "\n" + _url("more synthetic text " * 100)
    texts = list(shared.base64_texts(text))
    assert len(texts) == len(set(texts))
    assert sum(len(t) for t in texts) <= 16 * len(text)
    words = "several plain words in a row, " * 200
    assert sum(len(t) for t in shared.base64_texts(words)) <= 16 * len(words)


# ================================================================== P131's mutants P04, P05, P06


def test_p04_format_characters_are_removed_between_the_decoding_steps() -> None:
    """P131 P04 (survived): one character of the canary written as ``%``, a
    percent-written zero-width space, and its two hex digits. The second step sees
    the escape only if the format character is removed after the first."""
    first, rest = CANARY[0], CANARY[1:]
    text = "%" + _pct(ZWSP) + f"{ord(first):02X}" + rest
    assert shared.still_encoded(text)
    facts = _facts(text.encode())
    assert not facts.allowed
    assert "DOUBLE_ENCODING" in facts.reasons
    assert _g05_body(_jbody(text)) is not None
    assert not shared.still_encoded("%" + f"{ord(first):02X}" + rest)  # one level only


def _html(text: str) -> str:
    return "".join(f"&#{ord(c)};" for c in text)


P05_CASES = {
    "canary-base64-percent": (_pct(_enc(CANARY)), "CANARY"),
    "secret-base64-html": (_html(_enc(SECRET)), "FINGERPRINT"),
    "secret-base64-percent": (_pct(_enc(SECRET)), "FINGERPRINT"),
    "canary-base64-backslash-u": (
        "".join(f"\\u{ord(c):04x}" for c in _enc(CANARY)),
        "CANARY",
    ),
}


@pytest.mark.parametrize("case", list(P05_CASES))
def test_p05_p06_base64_inside_a_decoded_form_is_read_by_both(case: str) -> None:
    """P131 P05 (G08) and P06 (G05), survived: the base64 text appears only once the
    text is decoded, so it must be looked for in every decoded form."""
    text, kind = P05_CASES[case]
    assert _enc(CANARY) not in text
    assert _enc(SECRET) not in text
    rule = G08_RULE[kind]
    assert (rule, "base64") in _found(text.encode())
    assert (rule, "json_base64") in _found(_jbody(text))
    assert _g05_body(_jbody(text)) == f"INSPECT:{kind}:body"
    assert _g05(_raw(body=b"{}", query=(("q", text),))) == f"INSPECT:{kind}:query"
    assert not _facts(text.encode()).allowed
