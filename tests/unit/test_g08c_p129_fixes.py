"""pre-3a G08c: the fixes decided after the P129 review (docs/reviews/G08C_P129_FIXES.md).

#1 One set of text rules (``agent_core_textscan.text``) for G05's Final Egress Inspector
   and G08's SAG scanner, G05's form: format characters removed before decoding, a text
   still encoded after one decoding of each kind refused (``DOUBLE_ENCODING``), the
   strings of a JSON text read.
#2 A registered secret is found anywhere in the text, whatever stands next to it.
#3 G08's entropy rule leaves out UUIDs, hex runs and the segments of a RECORD's paths.
#4 Space-like characters count as a space; a base64 run is also read decoded.
#5 ``live_smoke`` takes a RECORD only in the record shape the owner allows.
#6 ``repr(StoreRequest)`` hides the data.
#9 Tests for the P129 mutants that survived.

Every secret-like value is built at run time from a seed and never printed. Cost: $0.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import random
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from agent_core.safety import sag_checks as sag
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    LiveSmokeRefusedError,
    Profile,
    SagAuditFacts,
    SagLimits,
    SagRefusedError,
    StoreRequest,
    Target,
    admit,
    check_live_smoke_task,
    check_store,
)
from agent_core_egress import inspector as g05i
from agent_core_egress import request as g05r
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.request import CanonicalRequest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_KEY = b"s" * 32
AUDIT_KEY = b"a" * 32
G05_KEY = b"k" * 32
JSON_TYPE = "application/json"
ZWSP = chr(0x200B)
BS = chr(92)


class _Shared:
    """``agent_core_textscan.text``, imported at first use (each test fails alone if missing)."""

    def __getattr__(self, name: str) -> Any:
        import importlib

        return getattr(importlib.import_module("agent_core_textscan.text"), name)


shared = _Shared()


def _b64(seed: str, n: int, alt: bytes = b"xy") -> str:
    raw = hashlib.sha512(seed.encode()).digest() + hashlib.sha512((seed + "2").encode()).digest()
    return base64.b64encode(raw, altchars=alt).decode().rstrip("=")[:n]


# Synthetic values (built here, never printed). The canary and the secret start with
# letters that are not hex digits, so a "%" before them is not a percent escape.
CANARY = "SYNTHCANARY" + _b64("g08c-canary", 6).upper()
SECRET = "Q" + _b64("g08c-secret", 19)  # 20 characters, no separator
SPLIT = "Q" + _b64("g08c-split-a", 9) + ";" + _b64("g08c-split-b", 9)  # G08b's kind
RECORD_KEYS = frozenset({"run_id", "path", "hash", "event", "count", "ok", "note", "key"})


def _limits() -> SagLimits:
    """Built per test, so a test fails alone (not the whole file) where the fields are missing."""
    return SagLimits(
        max_bytes={t: 1 << 20 for t in Target},
        max_retention_days={t: 30 for t in Target},
        record_keys=RECORD_KEYS,
        max_record_bytes=512,
    )


def _scanner() -> CredentialScanner:
    fps = frozenset(sag.fingerprint(s, SCAN_KEY) for s in (SECRET, SPLIT))
    return CredentialScanner(scan_key=SCAN_KEY, fingerprints=fps, canaries=(CANARY,))


def _inspector() -> FinalEgressInspector:
    fps = frozenset(g05i.fingerprint(s, G05_KEY) for s in (SECRET, SPLIT))
    return FinalEgressInspector(canaries=(CANARY,), fingerprint_key=G05_KEY, fingerprints=fps)


def _req(**kw: Any) -> StoreRequest:
    base: dict[str, Any] = {
        "target": Target.ARTIFACT,
        "form": Form.BODY,
        "data": b"plain synthetic text",
        "labels": frozenset({Label.PUBLIC}),
        "encryption_key_id": "kms-1",
        "lineage_ref": "lineage-1",
        "retention_days": 1,
        "profile": Profile.STANDARD,
    }
    base.update(kw)
    if base["target"] is Target.REQUEST_RECORD and "head" not in base:
        # G13: a request record carries its head in every form (REQUEST_HEAD_REQUIRED
        # without); these tests are about the other rules, so a clean head goes with it.
        base["head"] = b"POST /v1/messages\n"
    return StoreRequest(**base)


def _facts(data: bytes, **kw: Any) -> SagAuditFacts:
    return check_store(_req(data=data, **kw), scanner=_scanner(), limits=_limits(),
                       audit_key=AUDIT_KEY)  # fmt: skip


def _rules(data: bytes) -> set[str]:
    return {f.rule for f in _scanner().scan(data, AUDIT_KEY)}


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


def _g05(req: CanonicalRequest) -> str | None:
    try:
        _inspector().inspect(req)
    except EgressRefusedError as exc:
        return exc.reason
    return None


def _g05_body(body: bytes) -> str | None:
    return _g05(_raw(body=body))


def _jbody(text: str) -> bytes:
    return json.dumps({"t": text}).encode()


def _pct(s: str) -> str:
    return "".join(f"%{b:02X}" for b in s.encode())


# ================================================================== #1 one set of rules


def _double_cases() -> dict[str, str]:
    first, rest = CANARY[0], CANARY[1:]
    return {
        "c05-canary-pct-pct": _pct(CANARY).replace("%", "%25"),
        "c06-first-char-pct-pct": _pct(first).replace("%", "%25") + rest,
        "c10-html-amp": f"&amp;#{ord(first)};" + rest,
        "f04-secret-pct-pct": _pct(SECRET).replace("%", "%25"),
        "f08-split-separator-pct-pct": SPLIT.replace(";", "%253B"),
    }


DOUBLE = _double_cases()


@pytest.mark.parametrize("text", list(DOUBLE.values()), ids=list(DOUBLE))
def test_p129_a_double_encoding_is_refused_by_g08_as_by_g05(text: str) -> None:
    for data in (text.encode(), _jbody(text)):
        facts = _facts(data)
        assert not facts.allowed
        assert "DOUBLE_ENCODING" in facts.reasons
    assert _g05_body(_jbody(text)) == "INSPECT:DOUBLE_ENCODING:body"


def _inside_cases() -> dict[str, str]:
    first, rest = CANARY[0], CANARY[1:]
    code = f"{ord(first):02X}"
    return {
        "c15-percent": "%" + ZWSP + code + rest,
        "c16-html": "&" + ZWSP + f"#{ord(first)};" + rest,
        "c17-backslash-u": BS + ZWSP + f"u00{code}" + rest,
    }


INSIDE = _inside_cases()


@pytest.mark.parametrize("text", list(INSIDE.values()), ids=list(INSIDE))
def test_p129_a_format_character_inside_an_escape_is_removed_before_decoding(text: str) -> None:
    assert "CANARY" in _rules(text.encode())
    assert "CANARY" in _rules(_jbody(text))
    assert _g05_body(_jbody(text)) == "INSPECT:CANARY:body"


def test_p129_f02_a_secret_with_its_slash_written_as_json_escapes_is_found() -> None:
    secret = "Q" + _b64("g08c-slash-a", 12) + "/" + _b64("g08c-slash-b", 12)
    body = ('{"t": "' + secret.replace("/", BS + "/") + '"}').encode()
    scanner = CredentialScanner(
        scan_key=SCAN_KEY, fingerprints=frozenset({sag.fingerprint(secret, SCAN_KEY)}), canaries=()
    )
    found = [f for f in scanner.scan(body, AUDIT_KEY) if f.rule == "FINGERPRINT"]
    assert found
    assert {f.view for f in found} <= {"json_raw", "json_normal", "json_decoded"}  # the string
    inspector = FinalEgressInspector(
        canaries=(),
        fingerprint_key=G05_KEY,
        fingerprints=frozenset({g05i.fingerprint(secret, G05_KEY)}),
    )
    with pytest.raises(EgressRefusedError):
        inspector.inspect(_raw(body=body))


def test_p129_c11_a_backslash_u_text_inside_a_json_string_is_decoded() -> None:
    text = BS + f"u00{ord(CANARY[0]):02X}" + CANARY[1:]
    body = _jbody(text)  # the JSON text holds a doubled backslash
    assert BS + BS + "u00" in body.decode()
    assert "CANARY" in _rules(body)
    assert _g05_body(body) == "INSPECT:CANARY:body"


def test_the_escapes_of_a_json_text_itself_are_not_a_double_encoding() -> None:
    body = ('{"t": "' + BS + "u002541 caf" + BS + 'u00e9"}').encode()  # the string is "%41 café"
    facts = _facts(body)
    assert "DOUBLE_ENCODING" not in facts.reasons
    assert facts.allowed
    assert _g05_body(body) is None


def test_a_deep_json_text_is_refused_by_g08_as_by_g05() -> None:
    body = ("[" * 70 + "]" * 70).encode()
    assert "BODY_TOO_DEEP" in _facts(body).reasons


def test_g05_and_g08_use_the_same_rules() -> None:
    assert g05r.is_format_char is shared.is_format_char
    assert g05r.strip_format_chars is shared.strip_format_chars
    assert sag.is_format_char is shared.is_format_char
    assert sag.PATTERNS is shared.PATTERNS
    assert g05i.PATTERNS is shared.PATTERNS
    assert sag.SEPARATORS == g05i.SEPARATORS == shared.SEPARATORS
    assert sag.MIN_SECRET_CHARS == g05i.MIN_SECRET_CHARS == shared.MIN_SECRET_CHARS == 8
    assert g05r.json_strings is shared.json_strings
    assert g05r.json_too_deep is shared.json_too_deep


@pytest.mark.parametrize(
    "code", [0x3164, 0x180B, 0x180C, 0x180D, 0x180E, 0x180F, 0x17B4, 0x17B5, 0x200B, 0xFE0F]
)
def test_one_range_of_format_characters_in_both(code: int) -> None:
    assert shared.is_format_char(chr(code))
    text = CANARY[:5] + chr(code) + CANARY[5:]
    assert "CANARY" in _rules(text.encode())
    assert _g05(_raw(method="GET", body=b"", content_type=None, query=(("q", text),))) is not None


def _textscan_config(tmp_path: Path) -> Path:
    forbidden = (
        *("agent_core", "agent_core_egress", "agent_core_cli", "agent_core_broker"),
        *("agent_core_supervisor", "pydantic", "socket", "_socket", "ssl", "http", "urllib"),
        *("subprocess", "multiprocessing", "os", "pathlib", "io", "sqlite3", "ctypes"),
    )
    config = tmp_path / "textscan-contracts.toml"
    config.write_text(
        "[tool.importlinter]\n"
        'root_packages = ["agent_core_textscan"]\n'
        "include_external_packages = true\n\n"
        "[[tool.importlinter.contracts]]\n"
        'id = "textscan-pure"\n'
        'name = "G08c: the shared text rules import only the standard library'
        ' (no I/O, network or process)"\n'
        'type = "forbidden"\n'
        'source_modules = ["agent_core_textscan"]\n'
        "forbidden_modules = [" + ", ".join(f'"{m}"' for m in forbidden) + "]\n"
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


def test_the_shared_text_rules_import_only_the_standard_library(tmp_path: Path) -> None:
    result = _lint(_textscan_config(tmp_path), REPO_ROOT / "src")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 broken" in result.stdout


def test_a_planted_import_breaks_the_textscan_contract(tmp_path: Path) -> None:
    import shutil

    src = tmp_path / "src"
    shutil.copytree(REPO_ROOT / "src" / "agent_core_textscan", src / "agent_core_textscan",
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    target = src / "agent_core_textscan" / "text.py"
    target.write_text(target.read_text() + "\nimport os  # planted\n")
    result = _lint(_textscan_config(tmp_path), src)
    assert result.returncode != 0
    assert "broken" in result.stdout


# ================================================================== #2 a secret anywhere


def _around() -> dict[str, str]:
    s = SECRET
    return {
        "p02-full-stop": f"the value is {s}.",
        "p03-colon": f"value {s}: next",
        "p04-bang": f"{s}!",
        "p05-question": f"is it {s}?",
        "p06-at": f"user@{s}",
        "p07-hash": f"#{s}",
        "p08-url-segment": f"/v1/files/{s}/meta",
        "p12-double-star": f"**{s}**",
        "p13-dash": f"-{s}",
        "p14-star": f"*{s}*",
        "p15-percent": f"%{s}",
        "p16-file-name": f"/tmp/{s}.txt",  # noqa: S108 - a text, not a file
        "glued": f"x{s}y",
        "split-with-neighbours": "(" + SPLIT.replace(";", " ") + ").",
    }


AROUND = _around()


@pytest.mark.parametrize("text", list(AROUND.values()), ids=list(AROUND))
def test_p129_a_registered_secret_is_found_whatever_stands_next_to_it(text: str) -> None:
    assert "FINGERPRINT" in _rules(text.encode())
    assert _g05_body(_jbody(text)) == "INSPECT:FINGERPRINT:body"
    if "/" not in text and "%" not in text and "#" not in text:
        query = _g05(_raw(method="GET", body=b"", content_type=None, query=(("q", text),)))
        assert query == "INSPECT:FINGERPRINT:query"


def test_the_place_of_a_secret_found_inside_a_word_is_the_secret() -> None:
    text = f"see x{SECRET}y now"
    found = [f for f in _scanner().scan(text.encode(), AUDIT_KEY) if f.rule == "FINGERPRINT"]
    assert found
    assert text[found[0].start : found[0].end] == SECRET


def test_one_character_short_is_still_not_the_secret() -> None:
    assert "FINGERPRINT" not in _rules(f"x{SECRET[:-1]}.".encode())


def test_a_secret_of_seven_characters_cannot_be_registered() -> None:
    with pytest.raises(SagRefusedError, match="SECRET_TOO_SHORT"):
        sag.fingerprint("Qabcdef", SCAN_KEY)
    with pytest.raises(ValueError, match="SECRET_TOO_SHORT"):
        g05i.fingerprint("Qabcdef", G05_KEY)
    assert sag.fingerprint("Qabcdefg", SCAN_KEY).startswith("8:")


# ================================================================== #3 entropy


def _record(value: str, key: str = "note") -> bytes:
    return json.dumps({key: value}).encode()


def _entropy_found(data: bytes, form: Form = Form.RECORD) -> bool:
    facts = _facts(data, target=Target.JOURNAL, form=form)
    return any(f.rule == "ENTROPY" for f in facts.findings)


def _ids(seed: int) -> dict[str, list[str]]:
    rng = random.Random(seed)  # noqa: S311 - a fixed seed for repeatable samples

    def u() -> str:
        return str(uuid.UUID(int=rng.getrandbits(128), version=4))

    def h(n: int) -> str:
        return "".join(rng.choice("0123456789abcdef") for _ in range(n))

    return {
        "uuid-joined": [f"{u()}_{u()}" for _ in range(200)],
        "uuid-upper-joined": [f"{u().upper()}_{u()}" for _ in range(200)],
        "uuid-glued": [f"req{u()}x{u()}" for _ in range(200)],  # no edge for the hex rule
        "run-id": [f"run-2026120{rng.randrange(10)}-{h(8)}-{h(8)}-{h(8)}" for _ in range(200)],
        "sha256-prefixed": [f"sha256:{h(64)}" for _ in range(100)],
        "sha1-hex": [h(40) for _ in range(100)],
    }


@pytest.mark.parametrize("kind", ["uuid-joined", "uuid-upper-joined", "uuid-glued", "run-id",
                                  "sha256-prefixed", "sha1-hex"])  # fmt: skip
def test_fixed_id_shapes_are_not_measured(kind: str) -> None:
    values = _ids(7)[kind]
    assert sum(_entropy_found(_record(v, "run_id")) for v in values) == 0
    assert sum(_entropy_found(f"id {v} end".encode(), Form.BODY) for v in values[:20]) == 0


def _repo_paths() -> list[str]:
    paths = []
    for top in ("docs", "src", "tools"):
        for p in sorted((REPO_ROOT / top).rglob("*")):
            rel = p.relative_to(REPO_ROOT).as_posix()
            if p.is_file() and "__pycache__" not in rel and len(rel) >= 32:
                paths.append(rel)
    return paths


def test_the_paths_of_this_tree_in_a_record_are_not_taken_for_secrets() -> None:
    paths = _repo_paths()
    assert len(paths) > 100
    found = [p for p in paths if _entropy_found(_record(p, "path"))]
    assert found == []


def test_a_random_base64_value_in_a_record_is_still_found() -> None:
    rng = random.Random(11)  # noqa: S311 - a fixed seed for repeatable samples
    values = [base64.b64encode(rng.randbytes(32)).decode() for _ in range(200)]
    with_slash = [v for v in values if "/" in v]
    assert len(with_slash) > 50
    assert all(_entropy_found(_record(v, "key")) for v in values)


# ================================================================== #4 spaces and base64


@pytest.mark.parametrize("code", [0x00A0, 0x3000, 0x2028, 0x205F, 0x2800, 0x1680, 0x2009])
def test_p129_a_canary_split_by_a_space_like_character_is_found(code: int) -> None:
    text = CANARY[:6] + chr(code) + CANARY[6:]
    assert "CANARY" in _rules(text.encode())
    assert _g05_body(_jbody(text)) == "INSPECT:CANARY:body"


def test_the_normal_form_turns_space_like_characters_into_a_space() -> None:
    for code in (0x00A0, 0x3000, 0x2028, 0x205F, 0x2800, 0x0009, 0x000A):
        assert shared.normal("a" + chr(code) + "b") == "a b"


def test_p129_c27_a_base64_canary_is_found() -> None:
    text = "data " + base64.b64encode(CANARY.encode()).decode() + " end"
    assert "CANARY" in _rules(text.encode())
    assert any(f.view == "base64" for f in _scanner().scan(text.encode(), AUDIT_KEY))
    assert _g05_body(_jbody(text)) == "INSPECT:CANARY:body"


def test_a_base64url_secret_is_found() -> None:
    encoded = base64.urlsafe_b64encode(("x " + SECRET + " y").encode()).decode().rstrip("=")
    assert "FINGERPRINT" in _rules(f"v={encoded}".encode())
    assert _g05_body(_jbody(encoded)) == "INSPECT:FINGERPRINT:body"


def test_a_base64_run_is_measured_once_as_written() -> None:
    token = "Z" + _b64("g08c-token", 47)  # random text, itself base64-like
    text = "v " + base64.b64encode(token.encode()).decode() + " end"
    entropy = [f for f in _scanner().scan(text.encode(), AUDIT_KEY) if f.rule == "ENTROPY"]
    assert entropy
    assert all(f.view != "base64" for f in entropy)


def test_a_run_that_is_not_base64_text_is_left_as_it_is() -> None:
    noise = base64.b64encode(bytes(range(200, 256))).decode()  # not UTF-8 once decoded
    found = _scanner().scan(f"blob {noise}".encode(), AUDIT_KEY)
    assert all(f.view != "base64" for f in found)
    assert _g05_body(_jbody("plain words only")) is None


# ================================================================== #5 live_smoke RECORD


def _live(data: bytes, target: Target = Target.JOURNAL) -> tuple[str, ...]:
    return _facts(data, target=target, form=Form.RECORD, profile=Profile.LIVE_SMOKE).reasons


def test_a_record_in_the_allowed_shape_passes_live_smoke() -> None:
    record = json.dumps({"run_id": "run-1", "event": "done", "count": 3, "ok": True, "note": None})
    for target in Target:
        assert _live(record.encode(), target) == ()


RECORD_CASES = {
    "p129-answer-text": b"The weather today is sunny with light wind and a high of 18 degrees.",
    "not-json": b"run-1 done",
    "array": b'["run-1", "done"]',
    "other-key": b'{"run_id": "run-1", "answer": "sunny"}',
    "nested-object": b'{"run_id": {"x": 1}}',
    "nested-array": b'{"run_id": ["a"]}',
    "repeated-key": b'{"run_id": "a", "run_id": "b"}',
    "constant": b'{"count": NaN}',
    "float": b'{"count": 1.5}',
    "too-large": json.dumps({"note": "x" * 600}).encode(),
}


@pytest.mark.parametrize("data", list(RECORD_CASES.values()), ids=list(RECORD_CASES))
def test_p129_a_record_not_in_the_shape_is_a_body_in_live_smoke(data: bytes) -> None:
    reasons = _live(data)
    assert reasons[-1] == "LIVE_SMOKE_BODY"
    assert "BODY_NOT_ALLOWED" in reasons  # JOURNAL takes records only


def test_outside_live_smoke_the_record_is_taken_as_declared() -> None:
    reasons = _facts(
        RECORD_CASES["p129-answer-text"], target=Target.JOURNAL, form=Form.RECORD
    ).reasons
    assert reasons == ()


def test_the_record_shape_limits_are_checked() -> None:
    days = {t: 1 for t in Target}
    for keys, size in (
        (frozenset({1}), 10),
        (frozenset({"a"}), -1),
        ({"a"}, 10),
        (frozenset(), 10),
    ):
        with pytest.raises(SagRefusedError, match="BAD_LIMITS"):
            SagLimits(max_bytes=days, max_retention_days=days, record_keys=keys,  # type: ignore[arg-type]
                      max_record_bytes=size)  # fmt: skip


# ================================================================== #6 repr


def test_the_repr_of_a_request_hides_the_data() -> None:
    req = _req(data=CANARY.encode())
    text = repr(req)
    assert CANARY not in text
    assert CANARY.encode().hex() not in text
    assert f"data=<{len(CANARY)} bytes>" in text


def test_no_reason_message_or_record_carries_the_data() -> None:
    audit: list[SagAuditFacts] = []

    class Audit:
        def record(self, facts: SagAuditFacts) -> None:
            audit.append(facts)

    for target in Target:
        for form in Form:
            req = _req(target=target, form=form, data=f"x {CANARY} y".encode(),
                       labels=frozenset({Label.PERSONAL}))  # fmt: skip
            with pytest.raises(SagRefusedError) as exc:
                admit(req, scanner=_scanner(), limits=_limits(), audit_key=AUDIT_KEY, audit=Audit())
            parts = [str(exc.value), repr(exc.value), repr(exc.value.args), repr(req)]
            parts += [repr(exc.value.facts), json.dumps(audit[-1].to_record())]
            blob = " ".join(parts)
            assert CANARY.casefold() not in blob.casefold()


# ================================================================== #9 P129's survivors


def test_q02_html_then_backslash_u_is_decoded() -> None:
    text = "&#92;" + f"u00{ord(CANARY[0]):02X}" + CANARY[1:]
    assert "CANARY" in _rules(text.encode())


def test_q04_backslash_u_then_html_is_decoded() -> None:
    text = BS + "u0026#" + str(ord(CANARY[0])) + ";" + CANARY[1:]
    assert "CANARY" in _rules(text.encode())


def test_q05_an_encoded_format_character_is_found_in_the_decoded_normal_view() -> None:
    text = CANARY[:5] + "%E2%80%8B" + CANARY[5:]
    found = [f for f in _scanner().scan(text.encode(), AUDIT_KEY) if f.rule == "CANARY"]
    assert [f.view for f in found] == ["decoded_normal"]


def test_q06_a_full_width_canary_is_found_in_the_normal_view() -> None:
    wide = "".join(chr(ord(c) + 0xFEE0) for c in CANARY)
    found = [f for f in _scanner().scan(wide.encode(), AUDIT_KEY) if f.rule == "CANARY"]
    assert found[0].view == "normal"


def test_q07_surrogate_pairs_are_joined() -> None:
    smile = BS + "ud83d" + BS + "ude00"
    assert shared.decode_backslash_u(smile) == chr(0x1F600)
    assert shared.decode_backslash_u(BS + "ud83d") == chr(0xFFFD)  # a lone half is replaced
    text = f"{smile} {CANARY}"
    found = [f for f in _scanner().scan(text.encode(), AUDIT_KEY) if f.rule == "CANARY"]
    assert {f.view for f in found} >= {"raw", "decoded"}


def test_q08_the_findings_stop_at_max_findings() -> None:
    text = " ".join([SECRET] * 40)  # each place of a registered secret is a finding (#2)
    found = _scanner().scan(text.encode(), AUDIT_KEY)
    assert len(found) == sag.MAX_FINDINGS == 32


def _finding_hmac(part: str, key: bytes, domain: bytes = b"agent-core/sag/finding/v1\n") -> str:
    return hmac.new(key, domain + part.encode(), hashlib.sha256).hexdigest()


def test_q09_q27_a_findings_fingerprint_is_the_audit_keys_hmac_in_its_domain() -> None:
    found = [f for f in _scanner().scan(f"x {CANARY} y".encode(), AUDIT_KEY) if f.rule == "CANARY"]
    canary = shared.fold_canary(CANARY)
    assert found[0].fingerprint == _finding_hmac(canary, AUDIT_KEY)
    assert found[0].fingerprint != _finding_hmac(canary, SCAN_KEY)
    assert found[0].fingerprint != _finding_hmac(canary, AUDIT_KEY, b"")


def test_q11_the_action_hash_covers_the_labels() -> None:
    a = _facts(b"plain", labels=frozenset({Label.PUBLIC}))
    b = _facts(b"plain", labels=frozenset({Label.INTERNAL}))
    assert a.data_hash == b.data_hash
    assert a.action_hash != b.action_hash


def test_q17_a_canary_registered_in_full_width_is_found_in_half_width() -> None:
    wide = "".join(chr(ord(c) + 0xFEE0) for c in CANARY)
    scanner = CredentialScanner(scan_key=SCAN_KEY, fingerprints=frozenset(), canaries=(wide,))
    assert "CANARY" in {f.rule for f in scanner.scan(f"x {CANARY} y".encode(), AUDIT_KEY)}


def test_p129_11_a_canary_whose_casefold_decomposes_is_found_by_both() -> None:
    canary = "synthcanary" + chr(0x0390) + _b64("g08c-greek", 5)  # U+0390 casefolds to 3
    text = f"x {canary.upper()} y"
    scanner = CredentialScanner(scan_key=SCAN_KEY, fingerprints=frozenset(), canaries=(canary,))
    assert "CANARY" in {f.rule for f in scanner.scan(text.encode(), AUDIT_KEY)}
    assert "CANARY" in {f.rule for f in scanner.scan(f"x {canary} y".encode(), AUDIT_KEY)}
    inspector = FinalEgressInspector(canaries=(canary,), fingerprint_key=G05_KEY,
                                     fingerprints=frozenset())  # fmt: skip
    with pytest.raises(EgressRefusedError, match="INSPECT:CANARY:body"):
        inspector.inspect(_raw(body=_jbody(text)))


def test_q18_audit_failed_carries_the_facts() -> None:
    class Broken:
        def record(self, facts: SagAuditFacts) -> None:
            raise RuntimeError("down")

    with pytest.raises(SagRefusedError) as exc:
        admit(_req(), scanner=_scanner(), limits=_limits(), audit_key=AUDIT_KEY, audit=Broken())
    assert exc.value.args == ("AUDIT_FAILED",)
    assert exc.value.facts is not None
    assert exc.value.facts.decision == "ALLOWED"


def test_q25_the_task_check_refuses_a_profile_that_is_not_a_profile() -> None:
    with pytest.raises(LiveSmokeRefusedError) as exc:
        check_live_smoke_task("live_smoke", {"synthetic": True})  # type: ignore[arg-type]
    assert exc.value.reasons == ("BAD_PROFILE",)


@pytest.mark.parametrize("key_len", [0, 1, 32, 63, 64, 65, 100])
def test_the_window_hasher_is_the_hmac(key_len: int) -> None:
    key = bytes((7 * i + 3) % 256 for i in range(key_len))
    domain = b"agent-core/sag/fingerprint/v2\n"
    hasher = shared.WindowHasher(key, domain)
    for data in (b"", b"Q", SECRET.encode(), SECRET.encode() * 9):
        assert hasher.digest(data) == hmac.new(key, domain + data, hashlib.sha256).digest()
    assert hasher.digest(b"x") == hasher.digest(b"x")  # the kept states are not changed


# ================================================================== G08c mutants N34-N36, Q22


def test_a_format_character_inside_a_single_percent_escape_is_not_a_double_encoding() -> None:
    text = "x %" + ZWSP + "41 y"  # once decoded with the format character removed: "x A y"
    assert shared.still_encoded(text) is False
    for data in (text.encode(), _jbody(text)):
        assert "DOUBLE_ENCODING" not in _facts(data).reasons
    assert _g05_body(_jbody(text)) is None


@pytest.mark.parametrize("canary", ["abcd   efg", "abcdefg" + ZWSP], ids=["spaces", "format"])
def test_a_canary_shorter_than_eight_once_folded_cannot_be_registered(canary: str) -> None:
    assert len(canary) >= 8
    with pytest.raises(SagRefusedError, match="CANARY_TOO_SHORT"):
        CredentialScanner(scan_key=SCAN_KEY, fingerprints=frozenset(), canaries=(canary,))
    with pytest.raises(ValueError, match="CANARY_TOO_SHORT"):
        FinalEgressInspector(canaries=(canary,), fingerprint_key=G05_KEY, fingerprints=frozenset())


@pytest.mark.parametrize(("n", "found"), [(35, False), (36, True)])
def test_a_github_token_needs_thirty_six_characters(n: int, found: bool) -> None:
    text = "x ghp_" + ("ab" * 20)[:n] + " y"  # low entropy: only the pattern can find it
    assert ("PATTERN" in _rules(text.encode())) is found
    assert (_g05_body(_jbody(text)) == "INSPECT:CREDENTIAL_PATTERN:body") is found
