"""G08b: a registered secret is found also when it is written split by separators.

Decision 6 on G08's judgement points (G08 doc 8.1, 9.6): G05's Final Egress Inspector
and G08's SAG credential scanner register a known secret by the keyed hash of its
squeezed form (every separator removed, with its length), and look for it over runs of
whole pieces of the text, whatever separators stand between the pieces.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent_core.safety import sag_checks as sag
from agent_core.safety.sag_checks import CredentialScanner, SagRefusedError
from agent_core_egress import inspector
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.request import CanonicalRequest

KEY = b"k" * 32
OTHER_KEY = b"o" * 32
AUDIT_KEY = b"a" * 32
JSON = "application/json"

# Fake known secrets for the checks (none is a real credential).
PLAIN = "plainsecretvalue01"
B64 = "c2VjcmV0dmFsdWUwMQ=="
SEMI = "pass;word;value01"
SPACE = "two words value01"
UUID = "550e8400-e29b-41d4-a716-446655440000"
# G08 doc 8.1: the four secrets of the probe; the last three were not found.
PROBE = (PLAIN, B64, SEMI, SPACE)
PROBE_IDS = ("plain", "base64", "semicolon", "space")


def _g08(*secrets: str) -> CredentialScanner:
    return CredentialScanner(
        scan_key=KEY, fingerprints=frozenset(sag.fingerprint(s, KEY) for s in secrets), canaries=()
    )


def _g08_rules(text: str, *secrets: str) -> set[str]:
    return {f.rule for f in _g08(*secrets).scan(text.encode(), AUDIT_KEY)}


def _g05(*secrets: str) -> FinalEgressInspector:
    return FinalEgressInspector(
        canaries=(),
        fingerprint_key=KEY,
        fingerprints=frozenset(inspector.fingerprint(s, KEY) for s in secrets),
    )


def _raw(**kw: Any) -> CanonicalRequest:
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


def _g05_reason(req: CanonicalRequest, *secrets: str) -> str | None:
    try:
        _g05(*secrets).inspect(req)
    except EgressRefusedError as exc:
        return exc.reason
    return None


def _body(text: str) -> CanonicalRequest:
    return _raw(method="POST", content_type=JSON, body=json.dumps({"t": text}).encode())


def _g05_found_everywhere(text: str, secret: str) -> None:
    assert _g05_reason(_body(text), secret) == "INSPECT:FINGERPRINT:body"
    assert _g05_reason(_raw(query=(("q", text),)), secret) == "INSPECT:FINGERPRINT:query"
    assert _g05_reason(_raw(headers=(("accept", text),)), secret) == "INSPECT:FINGERPRINT:header"


# ------------------------------------------------------------------ the G08 8.1 scene


@pytest.mark.parametrize("secret", PROBE, ids=PROBE_IDS)
def test_the_g08_probe_secrets_are_found_by_g08(secret: str) -> None:
    assert "FINGERPRINT" in _g08_rules(f"x {secret} y", secret)


@pytest.mark.parametrize("secret", PROBE, ids=PROBE_IDS)
def test_the_g08_probe_secrets_are_found_by_g05(secret: str) -> None:
    _g05_found_everywhere(f"x {secret} y", secret)


# ------------------------------------------------------------------ written split

SPLITS = (" ", "\n", "\t", "-", ".", "/", ":", "_", ";", "=", " - ", ".\n", "  ")
SPLIT_IDS = ("space", "newline", "tab", "dash", "dot", "slash", "colon", "underscore",
             "semicolon", "equals", "spaced-dash", "dot-newline", "two-spaces")  # fmt: skip


@pytest.mark.parametrize("sep", SPLITS, ids=SPLIT_IDS)
def test_a_secret_written_with_other_separators_is_found(sep: str) -> None:
    text = f"note: {sep.join(('pass', 'word', 'value01'))} end"
    assert "FINGERPRINT" in _g08_rules(text, SEMI)
    assert _g05_reason(_body(text), SEMI) == "INSPECT:FINGERPRINT:body"


def test_a_secret_with_separators_is_found_written_without_them() -> None:
    squeezed = UUID.replace("-", "")
    for text in (f"id {squeezed} ok", f"id {UUID.replace('-', ' ')} ok", f"id {UUID} ok"):
        assert "FINGERPRINT" in _g08_rules(text, UUID)
        _g05_found_everywhere(text, UUID)


def test_a_secret_at_the_start_and_end_of_the_text_is_found() -> None:
    assert "FINGERPRINT" in _g08_rules("pass word value01", SEMI)
    assert _g05_reason(_raw(query=(("q", "pass word value01"),)), SEMI) == (
        "INSPECT:FINGERPRINT:query"
    )


# ------------------------------------------------------------------ not found


@pytest.mark.parametrize(
    "text",
    [
        "pass+word+value01",  # split by a character that is not a separator
        "pass word value0",  # one character short
    ],
    ids=["plus", "short"],
)
def test_what_is_not_the_secret_is_not_found(text: str) -> None:
    assert "FINGERPRINT" not in _g08_rules(text, PLAIN, SEMI)
    assert _g05_reason(_body(text), PLAIN, SEMI) != "INSPECT:FINGERPRINT:body"


@pytest.mark.parametrize(
    "text",
    [
        "x" + PLAIN + "y",  # glued to other letters at both ends
        "x" + PLAIN + " y",  # glued at the start
        "x " + PLAIN + "y",  # glued at the end
        "xpass word value01",  # starts inside a piece
        "pass word value01x",  # ends inside a piece
    ],
    ids=["glued", "glued-start", "glued-end", "inside-start", "inside-end"],
)
def test_g08c_a_secret_glued_to_other_letters_is_found(text: str) -> None:
    """G08c (P129 #2): every window of the squeezed text is compared, so what stands
    next to a secret no longer hides it (G08b did not find these)."""
    assert "FINGERPRINT" in _g08_rules(text, PLAIN, SEMI)
    assert _g05_reason(_body(text), PLAIN, SEMI) == "INSPECT:FINGERPRINT:body"


# ------------------------------------------------------------------ other views


def test_a_split_secret_in_full_width_letters_is_found() -> None:
    wide = "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in "pass word value01")
    assert "FINGERPRINT" in _g08_rules(f"x {wide} y", SEMI)
    assert _g05_reason(_body(f"x {wide} y"), SEMI) == "INSPECT:FINGERPRINT:body"


def test_a_secret_split_by_percent_encoded_spaces_is_found() -> None:
    text = "pass%20word%20value01"
    assert "FINGERPRINT" in _g08_rules(f"x {text} y", SEMI)
    assert _g05_reason(_raw(query=(("q", text),)), SEMI) == "INSPECT:FINGERPRINT:query"


# ------------------------------------------------------------------ registering


@pytest.mark.parametrize("module", [inspector.fingerprint, sag.fingerprint], ids=["g05", "g08"])
def test_the_registration_is_the_length_and_the_keyed_hash_of_the_squeezed_form(
    module: Any,
) -> None:
    value = module(SEMI, KEY)
    length, _, digest = value.partition(":")
    assert length == "15"  # "passwordvalue01": 4 + 4 + 7 characters
    assert len(digest) == 64
    assert all(c in "0123456789abcdef" for c in digest)
    assert value == module("pass word value01", KEY) == module("pass-word.value01", KEY)
    assert value != module(SEMI, OTHER_KEY)
    for part in (SEMI, "passwordvalue01", "pass", "value01"):
        assert part not in value


def test_a_secret_shorter_than_eight_characters_when_squeezed_is_not_registered() -> None:
    for short in ("abc-def-g", "a b c d e f g", "--------", "1234567"):
        with pytest.raises(ValueError, match="SECRET_TOO_SHORT"):
            inspector.fingerprint(short, KEY)
        with pytest.raises(SagRefusedError, match="SECRET_TOO_SHORT"):
            sag.fingerprint(short, KEY)
    # G06g (Q15 3-2): eight characters of two kinds; one kind only is SECRET_TOO_WEAK.
    assert inspector.fingerprint("abcd-EFGH", KEY).startswith("8:")
    assert sag.fingerprint("abcd-EFGH", KEY).startswith("8:")


BAD_FORMS = ("0" * 64, "7:" + "0" * 64, "0:" + "0" * 64, "08:" + "0" * 64, "8:" + "0" * 63,
             "8:" + "0" * 64 + " ", "8:" + "A" * 64, "x:" + "0" * 64, "")  # fmt: skip
BAD_IDS = ("old-form", "seven", "zero", "leading-zero", "short-hash", "trailing-space",
           "upper-hex", "not-a-number", "empty")  # fmt: skip


@pytest.mark.parametrize("bad", BAD_FORMS, ids=BAD_IDS)
def test_a_registration_not_in_the_new_form_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="BAD_FINGERPRINT"):
        FinalEgressInspector(canaries=(), fingerprint_key=KEY, fingerprints=frozenset({bad}))
    with pytest.raises(SagRefusedError, match="BAD_FINGERPRINT"):
        CredentialScanner(scan_key=KEY, fingerprints=frozenset({bad}), canaries=())


# ------------------------------------------------------------------ where it was found


def test_g08_reports_the_place_in_the_text_as_written() -> None:
    text = "token: pass  word\nvalue01 end"
    found = [f for f in _g08(SEMI).scan(text.encode(), AUDIT_KEY) if f.rule == "FINGERPRINT"]
    assert found
    first = found[0]
    assert text[first.start : first.end] == "pass  word\nvalue01"
    assert first.view == "raw"


def test_several_secrets_of_different_lengths_are_each_found() -> None:
    text = f"a {PLAIN} b {UUID.replace('-', ' ')} c {SPACE.replace(' ', '/')}"
    found = [f for f in _g08(PLAIN, UUID, SPACE).scan(text.encode(), AUDIT_KEY)]
    spans = {text[f.start : f.end] for f in found if f.rule == "FINGERPRINT" and f.view == "raw"}
    assert spans == {PLAIN, UUID.replace("-", " "), SPACE.replace(" ", "/")}


# ------------------------------------------------------------------ the same in both


def test_the_separators_are_the_same_in_g05_and_g08() -> None:
    assert inspector.SEPARATORS == sag.SEPARATORS
    assert inspector.MIN_SECRET_CHARS == sag.MIN_SECRET_CHARS == 8
    for c in " \t\n\"'`{}[](),;&=<>|-_./:":
        assert c in sag.SEPARATORS
    for c in "+@#!~*" + chr(92):
        assert c not in sag.SEPARATORS
