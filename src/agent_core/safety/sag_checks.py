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

``agent_core.safety`` cannot import the Egress Gateway (``agent_core_egress``), so
the credential patterns and the decodings are written again here; the patterns are
checked to be the G05 inspector's in tests/unit/test_g08_sag_checks.py.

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
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from agent_core.types.errors import SafetyError

RULES_VERSION = 1
MIN_KEY_BYTES = 32
MIN_CANARY_CHARS = 8
MIN_TOKEN_CHARS = 32
MIN_SECRET_CHARS = 8
# G08b: the separators between the parts of a secret, besides every white space.
SEPARATORS = " \t\n\r\f\v\"'`{}[](),;&=<>|-_./:"
ENTROPY_BITS = 4.0
MAX_FINDINGS = 32
_FP_DOMAIN = b"agent-core/sag/fingerprint/v2\n"
_DATA_DOMAIN = b"agent-core/sag/data/v1\n"
_ACTION_DOMAIN = b"agent-core/sag/action/v1\n"
_FINDING_DOMAIN = b"agent-core/sag/finding/v1\n"

PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{36,}",
        r"\bgithub_pat_[A-Za-z0-9_]{40,}",
        r"\bsk-ant-[A-Za-z0-9_-]{20,}",
        r"\bsk-[A-Za-z0-9_-]{32,}",
        r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
        r"\bAIza[0-9A-Za-z_-]{35}",
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    )
)
_PIECE = re.compile("[^\\s" + re.escape(SEPARATORS) + "]+")
_SEPARATOR = re.compile("[\\s" + re.escape(SEPARATORS) + "]+")
_LONG_TOKEN = re.compile(rf"[A-Za-z0-9+/=_-]{{{MIN_TOKEN_CHARS},}}")
_HEX = re.compile(r"[0-9a-fA-F]+")
_REGISTRATION = re.compile(r"([1-9][0-9]{0,8}):([0-9a-f]{64})")
_BACKSLASH_U = re.compile(r"\\u([0-9A-Fa-f]{4})")
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")
# The format characters (G06d, Q10 2): category Cf, and the selectors and fillers
# that are not Cf but show nothing.
_FORMAT_EXTRA = (
    frozenset(range(0xFE00, 0xFE10))
    | frozenset(range(0xE0100, 0xE01F0))
    | frozenset(range(0x180B, 0x1810))
    | frozenset({0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0})
)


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


@dataclass(frozen=True, slots=True)
class StoreRequest:
    """C2 4.1's ``store(target, data, labels, purpose, lineage)``: ``data`` is the
    plain bytes before encryption."""

    target: Target
    form: Form
    data: bytes
    labels: frozenset[Label]
    encryption_key_id: str | None
    lineage_ref: str | None
    retention_days: int
    profile: Profile

    def __post_init__(self) -> None:
        ok = (
            type(self.target) is Target
            and type(self.form) is Form
            and type(self.data) is bytes
            and type(self.labels) is frozenset
            and all(type(label) is Label for label in self.labels)
            and _optional_ref(self.encryption_key_id)
            and _optional_ref(self.lineage_ref)
            and _count(self.retention_days)
            and type(self.profile) is Profile
        )
        if not ok:
            raise SagRefusedError("BAD_REQUEST")


@dataclass(frozen=True, slots=True)
class SagLimits:
    """The owner's limits per target. No defaults: every target needs both values."""

    max_bytes: Mapping[Target, int]
    max_retention_days: Mapping[Target, int]

    def __post_init__(self) -> None:
        for limits in (self.max_bytes, self.max_retention_days):
            if set(limits) != set(Target) or not all(_count(v) for v in limits.values()):
                raise SagRefusedError("BAD_LIMITS")


@dataclass(frozen=True, slots=True)
class Finding:
    """Where a credential was found: never the value (C2 4.5)."""

    rule: str  # PATTERN, FINGERPRINT, CANARY or ENTROPY
    view: str  # raw, normal, decoded or decoded_normal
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


def is_format_char(ch: str) -> bool:
    return unicodedata.category(ch) == "Cf" or ord(ch) in _FORMAT_EXTRA


def _strip(text: str) -> str:
    return "".join(ch for ch in text if not is_format_char(ch))


def _normal(text: str) -> str:
    return _strip(unicodedata.normalize("NFKC", _strip(text)))


def _fold(text: str) -> str:
    """Case is ignored for canaries (NFKC comes from the normal views)."""
    return text.casefold()


def _decode_percent(text: str) -> str:
    if "%" not in text:
        return text
    out = bytearray()
    i = 0
    while i < len(text):
        m = _PERCENT.match(text, i)
        if m is not None:
            out.append(int(m.group(1), 16))
            i = m.end()
        else:
            out.extend(text[i].encode("utf-8", "surrogatepass"))
            i += 1
    return out.decode("utf-8", "replace")


def _decode_backslash_u(text: str) -> str:
    if "\\u" not in text:
        return text
    joined = _BACKSLASH_U.sub(lambda m: chr(int(m.group(1), 16)), text)
    return joined.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _views(text: str) -> Iterator[tuple[str, str]]:
    """(name, text): the text, its normal form, and its decoded forms (each also
    normalised), each distinct text once."""
    seen: set[str] = set()

    def once(name: str, form: str) -> Iterator[tuple[str, str]]:
        if form not in seen:
            seen.add(form)
            yield name, form

    yield from once("raw", text)
    yield from once("normal", _normal(text))
    for first in (text, _decode_percent(text)):
        for second in (first, _decode_backslash_u(first)):
            for third in (second, html.unescape(second)):
                for form in (third, _decode_backslash_u(third)):
                    yield from once("decoded", form)
                    yield from once("decoded_normal", _normal(form))


def _entropy(token: str) -> float:
    counts = Counter(token)
    n = len(token)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _hmac(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


def _keyed(squeezed: str, key: bytes) -> str:
    return _hmac(key, _FP_DOMAIN, squeezed.encode("utf-8", "surrogatepass"))


def fingerprint(secret: str, key: bytes) -> str:
    """The registration of a known secret (C2 4.5, 6.2; G08b): the length of its
    squeezed form and that form's keyed hash, as ``"<length>:<hex>"``."""
    if type(key) is not bytes or len(key) < MIN_KEY_BYTES:
        raise SagRefusedError("KEY_TOO_SHORT")
    squeezed = _SEPARATOR.sub("", secret)
    if len(squeezed) < MIN_SECRET_CHARS:
        raise SagRefusedError("SECRET_TOO_SHORT")
    return f"{len(squeezed)}:{_keyed(squeezed, key)}"


def _registered(fingerprints: Collection[object]) -> dict[int, frozenset[str]]:
    """The registered hashes by the length of their squeezed form."""
    by_length: dict[int, set[str]] = {}
    for item in fingerprints:
        m = _REGISTRATION.fullmatch(item) if type(item) is str else None
        if m is None or int(m.group(1)) < MIN_SECRET_CHARS:
            raise SagRefusedError("BAD_FINGERPRINT")
        by_length.setdefault(int(m.group(1)), set()).add(m.group(2))
    return {n: frozenset(h) for n, h in by_length.items()}


def _squeezed_runs(text: str, lengths: frozenset[int]) -> Iterator[tuple[int, int, str]]:
    """(start, end, squeezed): each run of whole pieces of ``text`` whose squeezed text
    has one of ``lengths``; start and end are places in ``text``."""
    if not lengths:
        return
    spans = [m.span() for m in _PIECE.finditer(text)]
    squeezed = "".join(text[a:b] for a, b in spans)
    starts: list[int] = []
    ends: dict[int, int] = {}
    at = 0
    for i, (a, b) in enumerate(spans):
        starts.append(at)
        at += b - a
        ends[at] = i
    for i, at in enumerate(starts):
        for n in lengths:
            j = ends.get(at + n)
            if j is not None:
                yield spans[i][0], spans[j][1], squeezed[at : at + n]


# ------------------------------------------------------------------ the scanner


class CredentialScanner:
    """C2 4.1 (2): patterns, registered secrets by keyed fingerprint, canaries and
    entropy, in every view of the text. Holds no registered secret in plain text."""

    def __init__(
        self, *, scan_key: bytes, fingerprints: frozenset[str], canaries: tuple[str, ...]
    ) -> None:
        if type(scan_key) is not bytes or len(scan_key) < MIN_KEY_BYTES:
            raise SagRefusedError("KEY_TOO_SHORT")
        if any(type(c) is not str or len(c) < MIN_CANARY_CHARS for c in canaries):
            raise SagRefusedError("CANARY_TOO_SHORT")
        self._key = scan_key
        self._fingerprints = _registered(fingerprints)
        self._lengths = frozenset(self._fingerprints)
        self._canaries = tuple(_fold(_normal(c)) for c in canaries)

    @property
    def scan_key(self) -> bytes:
        return self._key

    def scan(self, data: bytes, audit_key: bytes) -> tuple[Finding, ...]:
        found: list[Finding] = []

        def add(rule: str, view: str, start: int, end: int, part: str) -> None:
            if len(found) < MAX_FINDINGS:
                fp = _hmac(audit_key, _FINDING_DOMAIN, part.encode("utf-8", "surrogatepass"))
                found.append(Finding(rule, view, start, end, fp))

        text = data.decode("utf-8", "replace")
        for view, form in _views(text):
            folded = _fold(form)
            for canary in self._canaries:
                at = folded.find(canary)
                if at >= 0:
                    add("CANARY", view, at, at + len(canary), canary)
            for start, end, run in _squeezed_runs(form, self._lengths):
                if _keyed(run, self._key) in self._fingerprints[len(run)]:
                    add("FINGERPRINT", view, start, end, form[start:end])
            for pattern in PATTERNS:
                p = pattern.search(form)
                if p is not None:
                    add("PATTERN", view, p.start(), p.end(), p.group())
            for t in _LONG_TOKEN.finditer(form):
                token = t.group()
                if not _HEX.fullmatch(token) and _entropy(token) >= ENTROPY_BITS:
                    add("ENTROPY", view, t.start(), t.end(), token)
        return tuple(found)


# ------------------------------------------------------------------ the decision


def _facts(
    req: StoreRequest,
    labels: frozenset[Label],
    reasons: list[str],
    findings: tuple[Finding, ...],
    audit_key: bytes,
) -> SagAuditFacts:
    unique = tuple(dict.fromkeys(reasons))
    data_hash = _hmac(audit_key, _DATA_DOMAIN, req.data)
    names = tuple(sorted(label.value for label in labels))
    action = json.dumps(
        [req.target.value, req.form.value, req.profile.value, names, len(req.data), data_hash],
        separators=(",", ":"),
    ).encode()
    return SagAuditFacts(
        decision="DENIED" if unique else "ALLOWED",
        reasons=unique,
        target=req.target,
        form=req.form,
        profile=req.profile,
        labels=names,
        size=len(req.data),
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
    if len(req.data) > limits.max_bytes[req.target]:
        return _facts(req, labels, ["TOO_LARGE"], (), audit_key)
    reasons: list[str] = []
    body = req.form is Form.BODY
    # 1. labels (C2 3.2): credentials live in the Gateway's vault only (C2.X3).
    if Label.CREDENTIAL in labels:
        reasons.append("CREDENTIAL_LABEL")
    # 2. credentials, in every form.
    findings = scanner.scan(req.data, audit_key)
    if findings:
        reasons.append("CREDENTIAL_FOUND")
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
