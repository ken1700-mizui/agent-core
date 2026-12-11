"""pre-3a G08: the Storage Authorization Gate's checks (C2 4.1-4.5) and the
``live_smoke`` rules (E 36, E.Z40). docs/reviews/G08_SAG_CHECKS.md.

Pure logic: no file, socket, clock or random source, and no encryption (the SAG
only checks that the encryption key id and the lineage reference are there). The
existing Phase 1 gate (``sag.admit_synthetic``) is unchanged; wiring the ``store()``
entry points, the Audit Writer and the PDP to these checks is integration work.

- ``check_store`` decides one write in the order of C2 4.1 and gathers every reason:
  size first (a write over the target's limit is not scanned), then the labels
  (C2 3.2), credentials (patterns, keyed fingerprints, canaries, entropy), the
  target's rules (C2 4.2), encryption and lineage, retention, and ``live_smoke``
  (no body is stored at all).
- ``admit`` hands the decision's facts to the audit port first; a failed audit
  stops the write even when it was allowed (C2 4.5).
- The facts and the errors never carry the data or a part of it: a finding is a
  rule name, the view it was found in, a position range and a keyed fingerprint.

``agent_core.safety`` cannot import the Egress Gateway (``agent_core_egress``); the
text rules both use (format characters, decodings, the normal form, the patterns,
the separators, JSON) are ``agent_core_textscan.text``'s (G08c, P129 #1).

G08b (decision 6 on G08's judgement points): a known secret is registered by the
keyed hash of its squeezed form (every ``SEPARATORS`` character and every white
space removed) and that form's length, as ``"<length>:<hex>"``. Each view is cut
into pieces at the separators; a run of whole pieces whose squeezed text has a
registered length is hashed and compared, so a secret is found whatever separators
stand between its parts, but only from the start of a piece to the end of one. The
finding's place is the run's place in the view as written. A squeezed secret shorter
than ``MIN_SECRET_CHARS`` is not registered; a registration in any other form is
refused. The rules are the G05 inspector's; tests/unit/test_g08b_split_secrets.py
keeps them equal.

G08c (P129; docs/reviews/G08C_P129_FIXES.md):
- #1 G05's reading: format characters are removed before decoding; a text still
  encoded after one decoding of each kind is refused (``DOUBLE_ENCODING``). A text
  that starts with ``{`` or ``[`` and parses as JSON also has each of its strings
  looked at (views ``json_*``), and the still-encoded check applies to the strings,
  not to the JSON text's own escapes; one nested deeper than ``MAX_JSON_DEPTH`` is
  refused (``BODY_TOO_DEEP``).
- #2 a registered secret is looked for in every window of its length of the squeezed
  view, at every place, so it is found whatever stands next to it.
- #3 the entropy rule leaves out UUIDs and hex runs of 8 or more, and measures a
  RECORD's ``/``-separated tokens (no ``+`` or ``=``) one segment at a time.
- #4 space-like characters count as a space; canaries are compared with the spaces
  dropped; a base64 run that decodes to UTF-8 text is also looked at (view ``base64``).
- #5 in ``live_smoke`` a RECORD is taken as one only in the owner's record shape
  (``SagLimits.record_keys``, ``max_record_bytes``); anything else is a body.
- #6 ``repr(StoreRequest)`` shows the data's size only. Reasons and the audited facts
  never carry the data; a traceback printed with its local variables can (a limit).

G12 (G11 decision point 6): a request record is shown with its head. ``request_head``
gives the one form of a request's method, path, query and headers; a ``StoreRequest``
of ``REQUEST_RECORD`` carries it in ``head``. The head is scanned as the data is (its
findings' views start with ``head_``; paths are measured a segment at a time), counts
for the size and the encoding rules and is part of the audited hash. A body for
``REQUEST_RECORD`` without a head is refused (``REQUEST_HEAD_REQUIRED``), so a secret in
a path is found here, before the request's approval is used.

G13 (review P135 #7): a ``REQUEST_RECORD`` without a head is refused in every form, a
RECORD too. A secret cut in two and put into two query pairs (or two header values) is
clean in each line of the head, so ``request_head`` adds, when there are two or more
pairs, a line of the query names joined, a line of the query values joined and a line
of the header values joined, each in the request's order with nothing between; the
scanner reads them like the other lines. Other cuts (a name and its value, parts out of
order, the path and a query value) are not joined: a limit.

G06g (Q15 3-2): a secret of fewer than two kinds of characters once squeezed (a common
word, words joined by separators, digits alone) is not registered (``SECRET_TOO_WEAK``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol

from agent_core.types.errors import SafetyError
from agent_core_textscan.text import MAX_JSON_DEPTH as MAX_JSON_DEPTH
from agent_core_textscan.text import MIN_SECRET_CHARS as MIN_SECRET_CHARS
from agent_core_textscan.text import PATTERNS as PATTERNS
from agent_core_textscan.text import SEPARATORS as SEPARATORS
from agent_core_textscan.text import (
    JsonObject,
    WindowHasher,
    base64_texts,
    decoded_forms,
    drop_spaces,
    fold_canary,
    json_strings,
    json_too_deep,
    looks_like_json,
    normal,
    secret_problem,
    squeezed,
    still_encoded,
    strip_format_chars,
    windows,
)
from agent_core_textscan.text import is_format_char as is_format_char

RULES_VERSION = 1
MIN_KEY_BYTES = 32
MIN_CANARY_CHARS = 8
MIN_TOKEN_CHARS = 32
ENTROPY_BITS = 4.0
MAX_FINDINGS = 32
_FP_DOMAIN = b"agent-core/sag/fingerprint/v2\n"
_DATA_DOMAIN = b"agent-core/sag/data/v1\n"
_RECORD_DOMAIN = b"agent-core/sag/request-record/v1\n"  # G12: a head and its data
_ACTION_DOMAIN = b"agent-core/sag/action/v1\n"
_FINDING_DOMAIN = b"agent-core/sag/finding/v1\n"

_LONG_TOKEN = re.compile(rf"[A-Za-z0-9+/=_-]{{{MIN_TOKEN_CHARS},}}")
_HEX = re.compile(r"[0-9a-fA-F]+")
_REGISTRATION = re.compile(r"([1-9][0-9]{0,8}):([0-9a-f]{64})")
# G08c #3: fixed id shapes, left out before the entropy is measured.
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_HEX_RUN = re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{8,}(?![A-Za-z0-9])")
_RECORD_VALUES = (str, int, bool, type(None))  # no float: the doc 3.5
_PATH_PART = re.compile(r"[^/_-]+")


class SagRefusedError(SafetyError):
    """The SAG refused a write, or could not decide it. ``reasons`` are fixed codes;
    ``facts`` is the audited decision when there is one."""

    code = "SAG_REFUSED"

    def __init__(self, *reasons: str, facts: SagAuditFacts | None = None) -> None:
        super().__init__(*reasons)
        self.facts = facts


class LiveSmokeRefusedError(SafetyError):
    """E 36: the ``live_smoke`` profile refused a task or a Gateway setting."""

    code = "LIVE_SMOKE_REFUSED"


class RequestOrderError(SafetyError):
    """C2 4.3: a request record step out of its order."""

    code = "REQUEST_ORDER_REFUSED"


class Label(StrEnum):
    """C2 3.1. ``unclassified`` is handled as ``confidential`` (C2 3.2)."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    PERSONAL = "personal"
    CREDENTIAL = "credential"
    UNCLASSIFIED = "unclassified"


class Target(StrEnum):
    """C2 4.2's stores (memory, B2 7.6, is Phase 5's)."""

    JOURNAL = "JOURNAL"
    CONTEXT_IR = "CONTEXT_IR"
    REQUEST_RECORD = "REQUEST_RECORD"
    MODEL_RESPONSE = "MODEL_RESPONSE"
    TOOL_OUTPUT = "TOOL_OUTPUT"
    ARTIFACT = "ARTIFACT"
    LOG = "LOG"
    CACHE = "CACHE"  # the persistent cache
    BACKUP = "BACKUP"


class Form(StrEnum):
    RECORD = "RECORD"  # fixed fields: ids, keyed hashes, refs, labels, states, sizes
    BODY = "BODY"  # a body, of any class


class Profile(StrEnum):
    STANDARD = "standard"
    LIVE_SMOKE = "live_smoke"


_SENSITIVE = frozenset({Label.CONFIDENTIAL, Label.PERSONAL, Label.UNCLASSIFIED})
_RECORDS_ONLY = frozenset({Target.JOURNAL, Target.LOG})
_ENCRYPTED_BLOBS = frozenset(
    {
        Target.CONTEXT_IR,
        Target.REQUEST_RECORD,
        Target.MODEL_RESPONSE,
        Target.TOOL_OUTPUT,
        Target.CACHE,
        Target.BACKUP,
    }
)
_CACHE_LABELS = frozenset({Label.PUBLIC, Label.INTERNAL})


def _optional_ref(value: object) -> bool:
    return value is None or (type(value) is str and value != "")


def _count(value: object) -> bool:
    return type(value) is int and value >= 0


@dataclass(frozen=True, slots=True, repr=False)
class StoreRequest:
    """C2 4.1's ``store(target, data, labels, purpose, lineage)``: ``data`` is the
    plain bytes before encryption. Its repr shows the data's size only (G08c #6).
    ``head`` (G12) is a request record's head (``request_head``); only
    ``REQUEST_RECORD`` has one."""

    target: Target
    form: Form
    data: bytes
    labels: frozenset[Label]
    encryption_key_id: str | None
    lineage_ref: str | None
    retention_days: int
    profile: Profile
    head: bytes = b""

    def __post_init__(self) -> None:
        ok = (
            type(self.target) is Target
            and type(self.form) is Form
            and type(self.data) is bytes
            and type(self.head) is bytes
            and (not self.head or self.target is Target.REQUEST_RECORD)
            and type(self.labels) is frozenset
            and all(type(label) is Label for label in self.labels)
            and _optional_ref(self.encryption_key_id)
            and _optional_ref(self.lineage_ref)
            and _count(self.retention_days)
            and type(self.profile) is Profile
        )
        if not ok:
            raise SagRefusedError("BAD_REQUEST")

    def __repr__(self) -> str:
        return (
            f"StoreRequest(target={self.target!r}, form={self.form!r}, "
            f"data=<{len(self.data)} bytes>, head=<{len(self.head)} bytes>, "
            f"labels={self.labels!r}, "
            f"encryption_key_id={self.encryption_key_id!r}, lineage_ref={self.lineage_ref!r}, "
            f"retention_days={self.retention_days!r}, profile={self.profile!r})"
        )


@dataclass(frozen=True, slots=True)
class SagLimits:
    """The owner's limits per target. No defaults: every target needs both values.
    G08c #5: ``record_keys`` (a non-empty frozenset of str) and ``max_record_bytes``
    are the record shape ``live_smoke`` takes as a RECORD."""

    max_bytes: Mapping[Target, int]
    max_retention_days: Mapping[Target, int]
    record_keys: frozenset[str]
    max_record_bytes: int

    def __post_init__(self) -> None:
        for limits in (self.max_bytes, self.max_retention_days):
            if set(limits) != set(Target) or not all(_count(v) for v in limits.values()):
                raise SagRefusedError("BAD_LIMITS")
        keys_ok = (
            type(self.record_keys) is frozenset
            and len(self.record_keys) > 0
            and all(type(k) is str for k in self.record_keys)
        )
        if not keys_ok or not _count(self.max_record_bytes):
            raise SagRefusedError("BAD_LIMITS")


@dataclass(frozen=True, slots=True)
class Finding:
    """Where a credential was found: never the value (C2 4.5)."""

    rule: str  # PATTERN, FINGERPRINT, CANARY or ENTROPY
    view: str  # raw, normal, decoded, decoded_normal or base64; json_<view> in a JSON string
    start: int
    end: int
    fingerprint: str  # the found part's HMAC under the audit key


@dataclass(frozen=True, slots=True)
class SagAuditFacts:
    """The audited decision (C2 4.1, 9.2): fixed fields, no body field."""

    decision: str
    reasons: tuple[str, ...]
    target: Target
    form: Form
    profile: Profile
    labels: tuple[str, ...]
    size: int
    data_hash: str
    action_hash: str
    findings: tuple[Finding, ...]

    @property
    def allowed(self) -> bool:
        return self.decision == "ALLOWED"

    def to_record(self) -> dict[str, object]:
        return {
            "rules_version": RULES_VERSION,
            "decision": self.decision,
            "reasons": list(self.reasons),
            "target": self.target.value,
            "form": self.form.value,
            "profile": self.profile.value,
            "labels": list(self.labels),
            "size": self.size,
            "data_hash": self.data_hash,
            "action_hash": self.action_hash,
            "findings": [
                {"rule": f.rule, "view": f.view, "start": f.start, "end": f.end,
                 "fingerprint": f.fingerprint}
                for f in self.findings
            ],
        }  # fmt: skip


class SagAuditPort(Protocol):
    def record(self, facts: SagAuditFacts) -> None: ...


# ------------------------------------------------------------------ text views


def _views(text: str) -> Iterator[tuple[str, str]]:
    """(name, text): the text, its normal form, its decoded forms (format characters
    removed first; each also normalised) and the base64 runs of those that decode to
    UTF-8 text (G08c #4), each distinct text once."""
    seen: set[str] = set()

    def once(name: str, form: str) -> Iterator[tuple[str, str]]:
        if form not in seen:
            seen.add(form)
            yield name, form

    yield from once("raw", text)
    yield from once("normal", normal(text))
    forms = list(decoded_forms(strip_format_chars(text)))
    for form in forms:
        yield from once("decoded", form)
        yield from once("decoded_normal", normal(form))
    for form in forms:
        for decoded in base64_texts(form):
            yield from once("base64", decoded)
            yield from once("base64", normal(decoded))


def _json_value(text: str) -> tuple[object, bool]:
    """(the parsed value or None, whether it is nested too deep). Only a text that
    starts with ``{`` or ``[`` is read as JSON (G08c #1: by its shape, not a name)."""
    if not looks_like_json(text):
        return None, False
    if json_too_deep(text):
        return None, True
    try:
        return json.loads(text, object_pairs_hook=JsonObject), False
    except ValueError:
        return None, False  # not JSON: the text is looked at as written only


def _entropy(token: str) -> float:
    counts = Counter(token)
    n = len(token)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _blank(m: re.Match[str]) -> str:
    return " " * len(m.group())


def _measured(form: str, record: bool) -> Iterator[tuple[int, int, str]]:
    """G08c #3: the tokens the entropy rule measures, with UUIDs and hex runs left out
    first; in a RECORD a token holding ``/`` but no ``+`` or ``=`` (a path) is
    measured one segment at a time, cut at ``/`` and at the ``_`` and ``-`` between
    the words of a file name (standard base64, the one alphabet with ``/``, has
    neither)."""
    cleared = _HEX_RUN.sub(_blank, _UUID.sub(_blank, form))
    for t in _LONG_TOKEN.finditer(cleared):
        token = t.group()
        if record and "/" in token and "+" not in token and "=" not in token:
            for part in _PATH_PART.finditer(token):
                if len(part.group()) >= MIN_TOKEN_CHARS:
                    yield t.start() + part.start(), t.start() + part.end(), part.group()
        else:
            yield t.start(), t.end(), token


def _hmac(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


def _keyed(squeezed_text: str, key: bytes) -> str:
    return _hmac(key, _FP_DOMAIN, squeezed_text.encode("utf-8", "surrogatepass"))


def fingerprint(secret: str, key: bytes) -> str:
    """The registration of a known secret (C2 4.5, 6.2; G08b): the length of its
    squeezed form and that form's keyed hash, as ``"<length>:<hex>"``."""
    if type(key) is not bytes or len(key) < MIN_KEY_BYTES:
        raise SagRefusedError("KEY_TOO_SHORT")
    problem = secret_problem(secret)
    if problem is not None:
        raise SagRefusedError(problem)
    form = squeezed(secret)
    return f"{len(form)}:{_keyed(form, key)}"


def _registered(fingerprints: Collection[object]) -> dict[int, frozenset[str]]:
    """The registered hashes by the length of their squeezed form."""
    by_length: dict[int, set[str]] = {}
    for item in fingerprints:
        m = _REGISTRATION.fullmatch(item) if type(item) is str else None
        if m is None or int(m.group(1)) < MIN_SECRET_CHARS:
            raise SagRefusedError("BAD_FINGERPRINT")
        by_length.setdefault(int(m.group(1)), set()).add(m.group(2))
    return {n: frozenset(h) for n, h in by_length.items()}


def _canary_form(text: str) -> str:
    return drop_spaces(fold_canary(text))[0]


def _fold_view(text: str) -> str:
    """A view casefolded and recomposed (NFC), to meet ``fold_canary``'s form (P129
    #11: U+0390 casefolds to three characters). NFC, not NFKC: a full-width
    text is folded by the normal views only, so a finding names the view it needed."""
    return unicodedata.normalize("NFC", text.casefold())


# ------------------------------------------------------------------ the scanner


class CredentialScanner:
    """C2 4.1 (2): patterns, registered secrets by keyed fingerprint, canaries and
    entropy, in every view of the text. Holds no registered secret in plain text."""

    def __init__(
        self, *, scan_key: bytes, fingerprints: frozenset[str], canaries: tuple[str, ...]
    ) -> None:
        if type(scan_key) is not bytes or len(scan_key) < MIN_KEY_BYTES:
            raise SagRefusedError("KEY_TOO_SHORT")
        if any(
            type(c) is not str
            or len(c) < MIN_CANARY_CHARS
            or len(_canary_form(c)) < MIN_CANARY_CHARS
            for c in canaries
        ):
            raise SagRefusedError("CANARY_TOO_SHORT")
        self._key = scan_key
        self._fingerprints = _registered(fingerprints)
        self._lengths = frozenset(self._fingerprints)
        self._hasher = WindowHasher(scan_key, _FP_DOMAIN)
        self._digests = {
            n: frozenset(bytes.fromhex(h) for h in hashes)
            for n, hashes in self._fingerprints.items()
        }
        self._canaries = tuple(_canary_form(c) for c in canaries)

    @property
    def scan_key(self) -> bytes:
        return self._key

    def _is_registered(self, window: str) -> bool:
        """``_keyed`` as bytes (a window is hashed at every place)."""
        data = window.encode("utf-8", "surrogatepass")
        return self._hasher.digest(data) in self._digests[len(window)]

    def scan(
        self, data: bytes, audit_key: bytes, *, form: Form | None = None
    ) -> tuple[Finding, ...]:
        """Every finding in every view of the data (at most ``MAX_FINDINGS``); a JSON
        text's strings too (views ``json_*``). ``form`` RECORD measures paths per
        segment (G08c #3)."""
        found: list[Finding] = []
        record = form is Form.RECORD

        def add(rule: str, view: str, start: int, end: int, part: str) -> None:
            if len(found) < MAX_FINDINGS:
                fp = _hmac(audit_key, _FINDING_DOMAIN, part.encode("utf-8", "surrogatepass"))
                found.append(Finding(rule, view, start, end, fp))

        def scan_text(text: str, prefix: str) -> None:
            for name, view_text in _views(text):
                view = prefix + name
                folded, places = drop_spaces(_fold_view(view_text))
                for canary in self._canaries:
                    at = folded.find(canary)
                    if at >= 0:
                        add("CANARY", view, places[at], places[at + len(canary) - 1] + 1, canary)
                for start, end, window in windows(view_text, self._lengths):
                    if self._is_registered(window):
                        add("FINGERPRINT", view, start, end, view_text[start:end])
                for pattern in PATTERNS:
                    p = pattern.search(view_text)
                    if p is not None:
                        add("PATTERN", view, p.start(), p.end(), p.group())
                if name == "base64":
                    continue  # the run itself was measured as written
                for start, end, token in _measured(view_text, record):
                    if not _HEX.fullmatch(token) and _entropy(token) >= ENTROPY_BITS:
                        add("ENTROPY", view, start, end, token)

        text = data.decode("utf-8", "replace")
        scan_text(text, "")
        value, _ = _json_value(text)
        for string in json_strings(value):
            scan_text(string, "json_")
        return tuple(found)


def _text_problems(data: bytes) -> list[str]:
    """G08c #1: ``BODY_TOO_DEEP`` for JSON nested too deep; ``DOUBLE_ENCODING`` for a
    text (or a JSON text's string) still encoded after one decoding of each kind."""
    text = data.decode("utf-8", "replace")
    value, too_deep = _json_value(text)
    if too_deep:
        return ["BODY_TOO_DEEP"]
    if value is None:
        texts: Iterator[str] = iter((text,))
    else:
        texts = json_strings(value)
    return ["DOUBLE_ENCODING"] if any(still_encoded(t) for t in texts) else []


def _reject_constant(name: str) -> object:
    raise ValueError(name)


def _in_record_shape(data: bytes, limits: SagLimits) -> bool:
    """G08c #5: a JSON object of the allowed keys, each once, whose values are strings,
    integers, booleans or null (no NaN or Infinity), within ``max_record_bytes``."""
    if len(data) > limits.max_record_bytes:
        return False
    try:
        value = json.loads(
            data.decode("utf-8"), object_pairs_hook=JsonObject, parse_constant=_reject_constant
        )
    except ValueError:  # UnicodeDecodeError and JSONDecodeError included
        return False  # not in the shape: read as a body
    if not isinstance(value, JsonObject):
        return False
    keys = [key for key, _ in value]
    return (
        len(set(keys)) == len(keys)
        and set(keys) <= limits.record_keys
        and all(isinstance(v, _RECORD_VALUES) for _, v in value)
    )


# ------------------------------------------------------------------ the decision


def _facts(
    req: StoreRequest,
    labels: frozenset[Label],
    reasons: list[str],
    findings: tuple[Finding, ...],
    audit_key: bytes,
) -> SagAuditFacts:
    unique = tuple(dict.fromkeys(reasons))
    size = len(req.data) + len(req.head)
    if req.head:  # G12: the head is part of what was decided
        framed = len(req.head).to_bytes(8, "big") + req.head + req.data
        data_hash = _hmac(audit_key, _RECORD_DOMAIN, framed)
    else:
        data_hash = _hmac(audit_key, _DATA_DOMAIN, req.data)
    names = tuple(sorted(label.value for label in labels))
    action = json.dumps(
        [req.target.value, req.form.value, req.profile.value, names, size, data_hash],
        separators=(",", ":"),
    ).encode()
    return SagAuditFacts(
        decision="DENIED" if unique else "ALLOWED",
        reasons=unique,
        target=req.target,
        form=req.form,
        profile=req.profile,
        labels=names,
        size=size,
        data_hash=data_hash,
        action_hash=_hmac(audit_key, _ACTION_DOMAIN, action),
        findings=findings,
    )


def check_store(
    req: StoreRequest, *, scanner: CredentialScanner, limits: SagLimits, audit_key: bytes
) -> SagAuditFacts:
    """Decide one write (C2 4.1's order); every reason found is kept, in order."""
    if type(audit_key) is not bytes or len(audit_key) < MIN_KEY_BYTES:
        raise SagRefusedError("KEY_TOO_SHORT")
    if hmac.compare_digest(audit_key, scanner.scan_key):
        raise SagRefusedError("KEYS_NOT_SEPARATE")
    labels = req.labels or frozenset({Label.CONFIDENTIAL, Label.UNCLASSIFIED})
    # 0. size first: a write over the target's limit is not read further.
    if len(req.data) + len(req.head) > limits.max_bytes[req.target]:
        return _facts(req, labels, ["TOO_LARGE"], (), audit_key)
    reasons: list[str] = []
    # G08c #5: in live_smoke a RECORD is one only in the owner's record shape; any
    # other data is a body, whatever it is called.
    body = req.form is Form.BODY or (
        req.profile is Profile.LIVE_SMOKE and not _in_record_shape(req.data, limits)
    )
    # 1. labels (C2 3.2): credentials live in the Gateway's vault only (C2.X3).
    if Label.CREDENTIAL in labels:
        reasons.append("CREDENTIAL_LABEL")
    # 2. credentials, in every form.
    findings = scanner.scan(req.data, audit_key, form=Form.BODY if body else Form.RECORD)
    if req.head:  # G12: a request's head is read as its data is (paths by segment)
        in_head = scanner.scan(req.head, audit_key, form=Form.RECORD)
        findings += tuple(replace(f, view="head_" + f.view) for f in in_head)
        findings = findings[:MAX_FINDINGS]
    if findings:
        reasons.append("CREDENTIAL_FOUND")
    # G08c #1: G05's reading (too deep JSON; still encoded after one decoding).
    reasons.extend(_text_problems(req.data))
    if req.head:
        reasons.extend(_text_problems(req.head))
    elif req.target is Target.REQUEST_RECORD:
        # G12: never a request without its head; G13: in every form, a RECORD too
        reasons.append("REQUEST_HEAD_REQUIRED")
    # 3. the target's rules (C2 4.2).
    if req.target in _RECORDS_ONLY:
        if body:
            reasons.append("BODY_NOT_ALLOWED")
    else:
        if req.target is Target.CACHE and not labels <= _CACHE_LABELS:
            reasons.append("LABEL_NOT_ALLOWED_FOR_TARGET")
        if body and req.target in _ENCRYPTED_BLOBS and req.encryption_key_id is None:
            reasons.append("ENCRYPTION_REQUIRED")
        # 4. encryption and lineage for confidential and personal bodies (C2 4.1 (4)).
        if body and labels & _SENSITIVE:
            if req.encryption_key_id is None:
                reasons.append("ENCRYPTION_REQUIRED")
            if req.lineage_ref is None:
                reasons.append("LINEAGE_REQUIRED")
    # 5. retention.
    if req.retention_days > limits.max_retention_days[req.target]:
        reasons.append("RETENTION_TOO_LONG")
    # 6. live_smoke stores no body (E 36, E.Z40).
    if req.profile is Profile.LIVE_SMOKE and body:
        reasons.append("LIVE_SMOKE_BODY")
    return _facts(req, labels, reasons, findings, audit_key)


def request_head(
    *,
    method: str,
    path: str,
    query: tuple[tuple[str, str], ...],
    headers: tuple[tuple[str, str], ...],
) -> bytes:
    """G12: the head of a request record, in one form: the method and the path on the
    first line, then a line ``name=value`` for each query pair and a line
    ``name: value`` for each header, in the request's order (the values as they are in
    the request, before any encoding for the wire). A part that is not a string or
    holds a line break is refused (``BAD_REQUEST``).

    G13: with two or more query pairs, a line of their names joined and a line of their
    values joined follow; with two or more headers, a line of their values joined
    (nothing between the parts): a secret cut over two pairs is one run there."""
    pairs = [*query, *headers] if type(query) is tuple and type(headers) is tuple else None
    if pairs is None or any(type(p) is not tuple or len(p) != 2 for p in pairs):
        raise SagRefusedError("BAD_REQUEST")
    parts = [method, path, *(part for pair in pairs for part in pair)]
    if any(type(p) is not str or "\n" in p or "\r" in p for p in parts):
        raise SagRefusedError("BAD_REQUEST")
    lines = [f"{method} {path}"]
    lines += [f"{name}={value}" for name, value in query]
    lines += [f"{name}: {value}" for name, value in headers]
    if len(query) > 1:
        lines.append("".join(name for name, _ in query))
        lines.append("".join(value for _, value in query))
    if len(headers) > 1:
        lines.append("".join(value for _, value in headers))
    try:
        return "".join(line + "\n" for line in lines).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise SagRefusedError("BAD_REQUEST") from exc


def admit(
    req: StoreRequest,
    *,
    scanner: CredentialScanner,
    limits: SagLimits,
    audit_key: bytes,
    audit: SagAuditPort,
) -> SagAuditFacts:
    """Decide, audit, then allow or refuse. No audit, no write (C2 4.5)."""
    facts = check_store(req, scanner=scanner, limits=limits, audit_key=audit_key)
    try:
        audit.record(facts)
    except Exception as exc:  # the write stops; the cause is kept (C2 4.5)
        raise SagRefusedError("AUDIT_FAILED", facts=facts) from exc
    if not facts.allowed:
        raise SagRefusedError(*facts.reasons, facts=facts)
    return facts


# ------------------------------------------------------------------ the request record (C2 4.3)


class RequestStep(StrEnum):
    BUILT = "BUILT"
    SAG_ADMITTED = "SAG_ADMITTED"
    EGRESS_CHECKED = "EGRESS_CHECKED"
    RECORD_STORED = "RECORD_STORED"
    PERMIT_CONSUMED = "PERMIT_CONSUMED"
    INSPECTED = "INSPECTED"
    SENT = "SENT"
    REFUSED = "REFUSED"


_ORDER = (
    RequestStep.BUILT,
    RequestStep.SAG_ADMITTED,
    RequestStep.EGRESS_CHECKED,
    RequestStep.RECORD_STORED,
    RequestStep.PERMIT_CONSUMED,
    RequestStep.INSPECTED,
    RequestStep.SENT,
)


class RequestRecordOrder:
    """One request's steps, in C2 4.3's order only. A SAG refusal ends it (C2.X6)."""

    def __init__(self) -> None:
        self._state: RequestStep | None = None

    @property
    def state(self) -> RequestStep | None:
        return self._state

    def _next(self) -> RequestStep | None:
        if self._state is None:
            return _ORDER[0]
        if self._state is RequestStep.REFUSED or self._state is _ORDER[-1]:
            return None
        return _ORDER[_ORDER.index(self._state) + 1]

    def advance(self, step: RequestStep) -> None:
        if step is not self._next():
            raise RequestOrderError("OUT_OF_ORDER")
        self._state = step

    def sag_refused(self) -> None:
        if self._state is not RequestStep.BUILT:
            raise RequestOrderError("OUT_OF_ORDER")
        self._state = RequestStep.REFUSED

    def may_send(self) -> bool:
        return self._state is RequestStep.INSPECTED


# ------------------------------------------------------------------ live_smoke, the PDP side (E 36)


def check_live_smoke_task(profile: Profile, task: Mapping[str, object]) -> None:
    """In ``live_smoke`` a task runs only when marked ``synthetic: true`` (the bool)."""
    if type(profile) is not Profile:
        raise LiveSmokeRefusedError("BAD_PROFILE")
    if profile is Profile.LIVE_SMOKE and task.get("synthetic") is not True:
        raise LiveSmokeRefusedError("NOT_SYNTHETIC")


def check_live_smoke_destinations(profile: Profile, destination_ids: Collection[str]) -> None:
    """In ``live_smoke`` the Gateway registers exactly one destination."""
    if type(profile) is not Profile:
        raise LiveSmokeRefusedError("BAD_PROFILE")
    if profile is Profile.LIVE_SMOKE and len(set(destination_ids)) != 1:
        raise LiveSmokeRefusedError("DESTINATIONS_NOT_ONE")


__all__ = [
    "ENTROPY_BITS",
    "MIN_CANARY_CHARS",
    "MIN_KEY_BYTES",
    "MIN_TOKEN_CHARS",
    "PATTERNS",
    "RULES_VERSION",
    "CredentialScanner",
    "Finding",
    "Form",
    "Label",
    "LiveSmokeRefusedError",
    "Profile",
    "RequestOrderError",
    "RequestRecordOrder",
    "RequestStep",
    "SagAuditFacts",
    "SagAuditPort",
    "SagLimits",
    "SagRefusedError",
    "StoreRequest",
    "Target",
    "admit",
    "check_live_smoke_destinations",
    "check_live_smoke_task",
    "check_store",
    "fingerprint",
]
