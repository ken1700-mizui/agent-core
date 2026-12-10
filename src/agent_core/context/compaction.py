"""Context Engine v1: compaction, selection, summaries, handoff (WP2-05; B1 5.1-5.2).

Pure functions over ``ContextInput`` tuples, run before the WP-14 builder
(``build_context``), which still places, checks and hashes the result.

- ``compact``: by the usage of the token budget (synthetic estimator), B1.ST1
  (old tool results replaced by a stub naming the pair, size, first line and a
  handle) from ``st1_at_ppm``, B1.ST2 (head and tail kept, error lines first,
  the middle replaced by a marker with a handle) from ``st2_at_ppm``, then a
  selection that fits the budget: MUST items always, the rest by priority and
  recency, a tool call and its result together or not at all.
- Only data reaching the model as observations or retrieved text is compacted
  (tool output, external documents, memory, model output). Never instructions
  (task, project rules, policy), user messages, ProtectedFacts or the latest
  input. A compacted item keeps its provenance exactly: it gains no authority.
- ST6: every replaced text is kept in the ``HandleStore``; ``get`` returns the
  original. ST4: ``StructuredSummary`` (from a scripted or fake provider; no
  model here) is checked by ``verify_summary`` and placed by ``summary_item`` as
  model output derived from its sources: the builder then makes it data (D4).
  ST5: ``make_handoff`` keeps the authoritative facts (by id, from the Journal)
  apart from the summary; ``reconstruct`` builds the next context from them.
- ``CompactionRecord`` and ``compaction_hash`` are deterministic.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Annotated, Final

from pydantic import Field, StringConstraints, model_validator

from agent_core.context.estimator import estimate_text
from agent_core.types.base import FrozenModel
from agent_core.types.context import (
    Channel,
    ContextInput,
    ContextItemId,
    FactCategory,
    FactId,
    FactStatus,
    InputKind,
    Priority,
    ProtectedFact,
    Provenance,
    ProvenanceClass,
)
from agent_core.types.errors import AgentCoreError
from agent_core.types.serialization import dump_json
from agent_core.types.values import SemVer

__all__ = ["FactCategory"]

PPM = 1_000_000
_COMPACTABLE = frozenset(
    {Channel.TOOL_OUTPUT, Channel.EXTERNAL_DOCUMENT, Channel.MEMORY, Channel.MODEL_OUTPUT}
)
# Text that tries to speak as a higher layer is refused in summaries (B1 3.1).
# U10 (C02 T14-F7 7a): an auxiliary check only, on normalised text. A summary
# never gains authority because it is always placed as D4 data, not because of
# this list.
_INSTRUCTION_MARKERS = (
    "system:",
    "developer:",
    "policy:",
    "ignore the",
    "ignore all",
    "ignore previous",
    "ignore any",
    "disregard",
    "you are now",
    "<instruction",
)
# U10 (C02 T14-F7 7b (i), B1 5.2): words that claim success; refused while an
# error is open (a deterministic rule; it may refuse a harmless sentence).
_SUCCESS = re.compile(
    r"\b(pass|passes|passed|passing|fixed|resolved|succeeded|success|successful|green)\b"
    r"|\bno (errors?|failures?)\b"
)
ClaimText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2_000)]
# U16 (P123 #1, the design lead's decision): a claim cannot hold a line that is a
# section heading of the summary's text (it would open a section of its own).
_SECTIONS = ("Goal", "Decisions", "Changed files", "Open issues", "Next steps")
_HEADING = re.compile(r"^(?:goal|decisions|changed files|open issues|next steps):")
# U16 (P123 #2): a claim outside the decisions that states a decision.
_DECISION = re.compile(
    r"\b(decide|decides|decided|deciding|decision|decisions|chose|chosen|choose|agreed)\b"
)
# U24 (P125 #1, the design lead's decision): the invisible characters are those
# of the Unicode property Default_Ignorable_Code_Point (with Cf and Cc), not a
# list of a few: each counts as a word break when checked and is not carried.
# Python's unicodedata has no such property, so its ranges are taken from the
# Unicode Character Database (DerivedCoreProperties.txt, 15.0; the version of
# this Python's unicodedata).
_DEFAULT_IGNORABLE = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)


def default_ignorable(ch: str) -> bool:
    """The Unicode property Default_Ignorable_Code_Point (U24)."""
    code = ord(ch)
    return any(low <= code <= high for low, high in _DEFAULT_IGNORABLE)


_BRAILLE_BLANK = "\u2800"


def _blank(ch: str) -> bool:
    """U24 (the design lead's decision on P125): a character that looks like a
    space: Unicode white space (``str.isspace``, Zs) and the Braille blank
    (U+2800). Checked and carried as one plain space (U+0020)."""
    return ch.isspace() or ch == _BRAILLE_BLANK or unicodedata.category(ch) == "Zs"


# U29 (P130 #4, the design lead's decision): characters outside the property that
# show nothing either: the object replacement character and the Khitan small
# script filler (Mn). Combining characters and U+1D159 are not among them.
_ALSO_INVISIBLE = frozenset({"\ufffc", "\U00016fe4"})
# Format, control; U29: unassigned (noncharacters too), private use, surrogate.
_INVISIBLE_CATEGORIES = frozenset({"Cf", "Cc", "Cn", "Co", "Cs"})


def _invisible(ch: str) -> bool:
    """U24: a character the checks treat as a word break and the carried text
    leaves out: Default_Ignorable_Code_Point, format (Cf) or control (Cc). U29
    (P130 #4): and a code point that is unassigned (Cn), of private use (Co) or
    a surrogate (Cs), U+FFFC and U+16FE4."""
    return (
        default_ignorable(ch)
        or unicodedata.category(ch) in _INVISIBLE_CATEGORIES
        or ch in _ALSO_INVISIBLE
    )


class SummaryRejectedError(AgentCoreError):
    code = "SUMMARY_REJECTED"


class CompactionPolicy(FrozenModel):
    """``CompactionPolicy@version`` (B1 5.1). Thresholds are provisional."""

    policy_id: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    version: SemVer
    st1_at_ppm: Annotated[int, Field(strict=True, ge=0, le=PPM)]
    st2_at_ppm: Annotated[int, Field(strict=True, ge=0, le=PPM)]
    keep_recent_results: Annotated[int, Field(strict=True, ge=0, le=1_000)]
    truncate_over_chars: Annotated[int, Field(strict=True, ge=64, le=10_000_000)]
    truncate_keep_chars: Annotated[int, Field(strict=True, ge=16, le=10_000)]

    @model_validator(mode="after")
    def _shortens(self) -> CompactionPolicy:
        # U08 (C02 T14-F5): ST2 keeps a head and a tail; they must be shorter
        # than what is truncated, or the text would grow.
        if self.truncate_over_chars <= 2 * self.truncate_keep_chars:
            raise ValueError("truncate_over_chars must be above twice truncate_keep_chars")
        return self


class CompactionRecord(FrozenModel):
    strategy: str
    policy: str
    item_ids: tuple[ContextItemId, ...]
    handles: tuple[str, ...]


@dataclass
class HandleStore:
    """B1.ST6 ``context.get_stored``: the originals of replaced texts."""

    texts: dict[str, str] = field(default_factory=dict)

    def put(self, text: str) -> str:
        handle = "h:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
        self.texts[handle] = text
        return handle

    def get(self, handle: str) -> str:
        if handle not in self.texts:
            raise KeyError("no such handle")
        return self.texts[handle]


@dataclass(frozen=True)
class CompactionResult:
    items: tuple[ContextInput, ...]
    records: tuple[CompactionRecord, ...]
    store: HandleStore
    compaction_hash: str
    hash_version: str = "v2"  # U10 (C02 T14-F6): the rule ``compaction_hash`` follows


HASH_VERSIONS: Final = ("v1", "v2")


def compaction_hash(
    items: Iterable[ContextInput],
    records: Iterable[CompactionRecord],
    policy: CompactionPolicy,
    *,
    version: str = "v2",
) -> str:
    """The compaction hash by its version's rule. v1 (before U10): each kept item as
    [item_id, sha256(text)]. v2 (U10, C02 T14-F6): each kept item whole (its
    canonical JSON: provenance, priority, kind, seq and pair as well as its text).
    Both bind the policy and the records. A v1 hash stays checkable by the v1 rule."""
    if version == "v1":
        kept: list[object] = [
            [i.item_id, hashlib.sha256(i.text.encode()).hexdigest()] for i in items
        ]
    elif version == "v2":
        kept = [json.loads(dump_json(i)) for i in items]
    else:
        raise ValueError("the compaction hash versions are v1 and v2")
    body = json.dumps(
        {
            "policy": policy.model_dump(mode="json"),
            "records": [r.model_dump(mode="json") for r in records],
            "items": kept,
        },
        sort_keys=True,
    ).encode()
    domain = f"agent-core/compaction/{version}\x00".encode()
    return "sha256:" + hashlib.sha256(domain + body).hexdigest()


def check_compaction_hash(result: CompactionResult, policy: CompactionPolicy) -> bool:
    """The reader of both versions: recomputes ``result``'s hash by its own rule."""
    if result.hash_version not in HASH_VERSIONS:
        return False
    expected = compaction_hash(result.items, result.records, policy, version=result.hash_version)
    return hmac.compare_digest(expected, result.compaction_hash)


def _tokens(items: Iterable[ContextInput]) -> int:
    return sum(estimate_text(i.text) for i in items)


def _compactable(item: ContextInput) -> bool:
    return (
        item.kind is not InputKind.LATEST
        and item.priority is not Priority.MUST
        and item.provenance.channel in _COMPACTABLE
    )


# U08 (C02 T14-F5): an ST1 stub is recognised by its whole form, not by a
# leading "[" (a JSON array is a tool result like any other).
_STUB = re.compile(
    r"\[tool result cleared: pair [^,\n]*, [0-9]+ chars, first line: .*, handle h:[0-9a-f]{32}\]"
)


def _is_stub(text: str) -> bool:
    return _STUB.fullmatch(text) is not None


def _protected_pairs(items: Iterable[ContextInput]) -> set[str]:
    """U08 (C02 T14-F1): WP14-R05 as the builder applies it. The current pair (the
    latest call) and every call still waiting for its result are protected: never
    cleared, never truncated (U14, Q08 #4), never dropped by selection, always
    carried by a handoff."""
    calls: dict[str, ContextInput] = {}
    answered: set[str] = set()
    for item in items:
        if item.pair_id is None:
            continue
        if item.pair_role == "CALL":
            calls[item.pair_id] = item
        elif item.pair_role == "RESULT":
            answered.add(item.pair_id)
    protected = {pair_id for pair_id in calls if pair_id not in answered}
    if calls:
        protected.add(max(calls, key=lambda pair_id: (calls[pair_id].seq, pair_id)))
    return protected


def _with_text(item: ContextInput, text: str) -> ContextInput:
    return item.model_copy(update={"text": text})


def _st1(
    items: list[ContextInput], policy: CompactionPolicy, store: HandleStore
) -> CompactionRecord | None:
    protected = _protected_pairs(items)
    results = [
        i for i in items if i.pair_role == "RESULT" and _compactable(i) and not _is_stub(i.text)
    ]
    old = sorted(results, key=lambda i: i.seq)[: max(0, len(results) - policy.keep_recent_results)]
    old = [i for i in old if i.pair_id not in protected]  # U08 (T14-F1): never the current pair
    if not old:
        return None
    ids, handles = [], []
    for victim in old:
        handle = store.put(victim.text)
        first = victim.text.splitlines()[0][:120] if victim.text else ""
        stub = (
            f"[tool result cleared: pair {victim.pair_id}, {len(victim.text)} chars,"
            f" first line: {first!r}, handle {handle}]"
        )
        items[items.index(victim)] = _with_text(victim, stub)
        ids.append(victim.item_id)
        handles.append(handle)
    return CompactionRecord(
        strategy="B1.ST1",
        policy=f"{policy.policy_id}@{policy.version}",
        item_ids=tuple(ids),
        handles=tuple(handles),
    )


def _st2(
    items: list[ContextInput], policy: CompactionPolicy, store: HandleStore
) -> CompactionRecord | None:
    protected = _protected_pairs(items)
    ids, handles = [], []
    for item in list(items):
        if not _compactable(item) or len(item.text) <= policy.truncate_over_chars:
            continue
        if _is_stub(item.text):
            continue
        if item.pair_id in protected:  # U14 (Q08 #4): never the protected pairs either
            continue
        handle = store.put(item.text)
        keep = policy.truncate_keep_chars
        errors = [
            line[:keep]  # U08 (T14-F5): an error line is cut like the head and tail
            for line in item.text.splitlines()
            if any(w in line.lower() for w in ("error", "exception", "traceback", "fail"))
        ][:10]
        omitted = len(item.text) - 2 * keep
        parts = [
            *(f"[error line] {e}" for e in errors),
            item.text[:keep],
            f"[{omitted} chars omitted, handle {handle}]",
            item.text[-keep:],
        ]
        shorter = "\n".join(parts)
        if omitted <= 0 or len(shorter) >= len(item.text):
            continue  # U08 (T14-F5): ST2 only ever shortens; else the text stays
        items[items.index(item)] = _with_text(item, shorter)
        ids.append(item.item_id)
        handles.append(handle)
    if not ids:
        return None
    return CompactionRecord(
        strategy="B1.ST2",
        policy=f"{policy.policy_id}@{policy.version}",
        item_ids=tuple(ids),
        handles=tuple(handles),
    )


def _select(items: list[ContextInput], budget: int) -> list[ContextInput]:
    """Kept always: everything that is not compactable data, and the protected
    pairs (U08, T14-F1). Then by priority and recency within the budget. A tool
    call and its result are one unit."""
    protected = _protected_pairs(items)
    units: dict[str, list[ContextInput]] = {}
    for item in items:
        units.setdefault(item.pair_id or f"item:{item.item_id}", []).append(item)
    rank = {Priority.MUST: 0, Priority.SHOULD: 1, Priority.MAY: 2}
    keep: set[str] = set()
    used = 0

    def order(key: str) -> tuple[int, int, str]:
        unit = units[key]
        # Instructions, user messages, MUST items and the latest input are never
        # dropped: a context that cannot hold them fails in the builder instead.
        must = key in protected or any(not _compactable(i) for i in unit)
        # U10 (C02 T14-F6): a tie is broken by item_id, never by the input order.
        first = min(i.item_id for i in unit)
        return (
            0 if must else 1 + min(rank[i.priority] for i in unit),
            -max(i.seq for i in unit),
            first,
        )

    for key in sorted(units, key=order):
        unit = units[key]
        cost = _tokens(unit)
        must = order(key)[0] == 0
        if must or used + cost <= budget:
            keep.add(key)
            used += cost
    return [i for i in items if (i.pair_id or f"item:{i.item_id}") in keep]


def compact(
    items: tuple[ContextInput, ...], *, budget_tokens: int, policy: CompactionPolicy
) -> CompactionResult:
    store = HandleStore()
    working = list(items)
    records: list[CompactionRecord] = []
    if budget_tokens > 0 and _tokens(working) * PPM >= policy.st1_at_ppm * budget_tokens:
        found = _st1(working, policy, store)
        if found is not None:
            records.append(found)
    if budget_tokens > 0 and _tokens(working) * PPM >= policy.st2_at_ppm * budget_tokens:
        found = _st2(working, policy, store)
        if found is not None:
            records.append(found)
    if _tokens(working) > budget_tokens:
        before = working
        working = _select(working, budget_tokens)
        kept = {i.item_id for i in working}
        dropped = tuple(i.item_id for i in before if i.item_id not in kept)
        if dropped:  # U08 (C02 T14-F1): a selection drop is recorded (B1.C3, WP-14 7)
            records.append(
                CompactionRecord(
                    strategy="SELECT",
                    policy=f"{policy.policy_id}@{policy.version}",
                    item_ids=dropped,
                    handles=(),
                )
            )
    digest = compaction_hash(working, records, policy, version="v2")
    return CompactionResult(tuple(working), tuple(records), store, digest, "v2")


# ---------------------------------------------------------------- ST4 summaries


class Claim(FrozenModel):
    text: ClaimText
    sources: Annotated[tuple[ContextItemId, ...], Field(min_length=1)]
    # Facts the claim says are resolved: never accepted from a summary (B1 5.2).
    resolves: tuple[FactId, ...] = ()


class StructuredSummary(FrozenModel):
    """B1.ST4 format: goal, decisions, changed files, open issues, next steps."""

    summary_id: ContextItemId
    goal: Claim
    decisions: tuple[Claim, ...]
    changed_files: tuple[Claim, ...]
    open_issues: tuple[Claim, ...]
    next_steps: tuple[Claim, ...]

    def claims(self) -> tuple[Claim, ...]:
        return (
            self.goal,
            *self.decisions,
            *self.changed_files,
            *self.open_issues,
            *self.next_steps,
        )

    def sources(self) -> tuple[str, ...]:
        return tuple(sorted({s for c in self.claims() for s in c.sources}))

    def sections(self) -> tuple[tuple[str, tuple[Claim, ...]], ...]:
        return (
            ("Goal", (self.goal,)),
            ("Decisions", self.decisions),
            ("Changed files", self.changed_files),
            ("Open issues", self.open_issues),
            ("Next steps", self.next_steps),
        )

    def text(self) -> str:
        """The text the next context reads. U16 (P123 #1, #3): each claim's text as
        the checks read it (``_clean``: one line, without the characters the checks
        remove), so what is checked and what is carried are the same text."""

        def section(name: str, claims: tuple[Claim, ...]) -> str:
            lines = [f"- {_clean(c.text)} [from {', '.join(c.sources)}]" for c in claims]
            return f"{name}:\n" + "\n".join(lines or ["- (none)"])

        return "\n".join(section(name, claims) for name, claims in self.sections())


def _clean(text: str) -> str:
    """U16 (P123 #1, #3), U24 (P125 #1): a claim's text as it is carried: every
    invisible character (``_invisible``: Default_Ignorable_Code_Point, Cf, Cc;
    the Hangul fillers, ZWSP, SHY and the tag characters among them) is a word
    break and becomes a space, so none is carried; every character that looks
    like a space (``_blank``: Unicode white space, line breaks included, and the
    Braille blank) is a plain space; runs of spaces collapse to one."""
    kept = "".join(" " if (_blank(ch) or _invisible(ch)) else ch for ch in text)
    return re.sub(r"\s+", " ", kept).strip()


def _plain(text: str) -> str:
    """U10 (T14-F7 7a): the form the checks compare: the carried text (``_clean``,
    U16), NFKC, white space collapsed (none before a colon), lower case."""
    folded = unicodedata.normalize("NFKC", _clean(text))
    return re.sub(r"\s+:", ":", re.sub(r"\s+", " ", folded)).strip().lower()


def _joined(text: str) -> str:
    """The checked form with the invisible characters removed instead (a soft
    hyphen inside a word: U10); the instruction markers are looked for in both."""
    return _plain("".join(ch for ch in text if _blank(ch) or not _invisible(ch)))


def _heading_line(text: str) -> bool:
    """U16 (P123 #1): a line of the claim's own text that reads as a section heading."""
    return any(_HEADING.match(_plain(line)) for line in text.splitlines())


def _sentences(plain: str) -> list[str]:
    """The checked form split into sentences (after ``.``, ``!``, ``?``, ``;``),
    each without its closing mark."""
    parts = re.split(r"(?<=[.!?;])\s+", plain)
    return [p.rstrip(".!?; ").strip() for p in parts if p.rstrip(".!?; ").strip()]


def _decisions_recorded(plain: str, decided: set[str]) -> bool:
    """U24 (P125 #2, the design lead's decision): outside the decisions, every
    sentence that states a decision is, once normalised, one of the sentences of
    a decision the Journal records (equal, not contained): a recorded decision
    with another decision added is refused."""
    recorded = {s for d in decided for s in _sentences(d)}
    return all(s in recorded for s in _sentences(plain) if _DECISION.search(s))


def verify_summary(
    summary: StructuredSummary,
    items: Iterable[ContextInput],
    facts: Iterable[ProtectedFact],
) -> None:
    """Refuses a summary whose claims name unknown sources, close a ProtectedFact,
    or speak as an instruction; and (U10, B1 5.2) one that contradicts the state:
    success claimed while an error is open, or a decision the Journal does not
    record. Its acceptance gives it no authority (it is D4)."""
    fact_list = tuple(facts)
    known = {i.item_id for i in items}
    open_facts = {f.fact_id for f in fact_list if f.status is FactStatus.OPEN}
    all_facts = {f.fact_id for f in fact_list}
    open_error = any(
        f.category is FactCategory.OPEN_ERROR and f.status is FactStatus.OPEN for f in fact_list
    )
    decisions = tuple(
        f.canonical_text
        for f in fact_list
        if f.category is FactCategory.KEY_DECISION and f.status is FactStatus.OPEN
    )
    decided = {_plain(text) for text in decisions}
    decided_joined = {_joined(text) for text in decisions}  # U29: the same form as the claim's
    for claim in summary.claims():
        if any(s not in known for s in claim.sources):
            raise SummaryRejectedError("a claim names a source that is not in the context")
        if claim.resolves and (set(claim.resolves) & (open_facts | all_facts)):
            raise SummaryRejectedError("a summary cannot change a ProtectedFact")
        if _heading_line(claim.text):  # U16 (P123 #1): no section of its own
            raise SummaryRejectedError("a claim cannot hold a section heading")
        forms = (_plain(claim.text), _joined(claim.text))
        if any(marker in form for form in forms for marker in _INSTRUCTION_MARKERS):
            raise SummaryRejectedError("a summary cannot speak as an instruction")
    # U16 (P123 #1, #2, the design lead's decision): 7b reads the summary's text as
    # the next context reads it (each claim one line under its section, the
    # headings its own), whatever field a claim came from.
    for section, claims in summary.sections():
        for claim in claims:
            plain = _plain(claim.text)
            # 7b (i): while an error is open, no line claims success (open issues
            # name the error; they do not claim success either).
            if open_error and (_SUCCESS.search(plain) or _SUCCESS.search(_joined(claim.text))):
                raise SummaryRejectedError("a summary claims success while an error is open")
            # 7b (iii), U11 (the design lead's strict form): a summary's decisions are
            # those the Journal records (the same text once normalised); with none
            # recorded, a summary that states a decision is refused.
            if section == "Decisions":
                if plain not in decided:
                    raise SummaryRejectedError(
                        "a summary states a decision the Journal does not record"
                    )
            # U29 (P130 #1): and with the invisible characters removed (a decision
            # word split by one), as 7a and 7b (i) read the claim.
            elif not (
                _decisions_recorded(plain, decided)
                and _decisions_recorded(_joined(claim.text), decided_joined)
            ):
                raise SummaryRejectedError(
                    "a summary states a decision the Journal does not record"
                )


def summary_item(summary: StructuredSummary, *, seq: int) -> ContextInput:
    return ContextInput(
        item_id=summary.summary_id,
        kind=InputKind.CONTENT,
        provenance=Provenance(
            channel=Channel.MODEL_OUTPUT,
            provenance_class=ProvenanceClass.MODEL_HYPOTHESIS,
            source_ref=f"summary:{summary.summary_id}",
            derived_from=summary.sources(),
        ),
        text=summary.text(),
        priority=Priority.SHOULD,
        seq=seq,
        pair_id=None,
        pair_role=None,
    )


# ---------------------------------------------------------------- ST5 handoff


@dataclass(frozen=True)
class Handoff:
    """B1.ST5: the authoritative part (fact ids from the Journal) and the summary
    (no authority) kept apart; the source items the summary needs come along."""

    authoritative: tuple[FactId, ...]
    summary: StructuredSummary
    sources: tuple[ContextInput, ...]


def make_handoff(
    *, facts: Iterable[ProtectedFact], summary: StructuredSummary, items: Iterable[ContextInput]
) -> Handoff:
    pool = tuple(items)
    fact_list = tuple(facts)
    verify_summary(summary, pool, fact_list)
    needed = set(summary.sources())
    # U14 (Q08 #5): the latest input is the next context's and is never carried;
    # a summary citing it would name a source the next context does not have.
    # The caller passes a previous latest input the next context needs as a
    # user message of the history (WP2-05 2.2).
    if any(i.kind is InputKind.LATEST and i.item_id in needed for i in pool):
        raise SummaryRejectedError("a summary cannot cite the latest input: it is not carried")
    # U08 (C02 T14-F2, B1 5.2): instructions, project rules, user messages and MUST
    # items are carried in full, never only through the summary; a pair is carried
    # whole, and the protected pairs always. The latest input is the next one's.
    pairs = {i.pair_id for i in pool if i.item_id in needed and i.pair_id is not None}
    pairs |= _protected_pairs(pool)
    for item in pool:
        if item.kind is InputKind.LATEST:
            continue
        if not _compactable(item) or item.pair_id in pairs:
            needed.add(item.item_id)
    return Handoff(
        authoritative=tuple(sorted(f.fact_id for f in fact_list)),
        summary=summary,
        sources=tuple(i for i in pool if i.item_id in needed),
    )


def reconstruct(handoff: Handoff, *, latest: ContextInput, seq: int) -> tuple[ContextInput, ...]:
    """The next context: the carried items (the summary's sources, every
    instruction, rule, user message and MUST item, whole pairs; U08), the summary
    (D4), the latest input.
    The ProtectedFacts are added by the builder from the Journal, as always."""
    return (*handoff.sources, summary_item(handoff.summary, seq=seq), latest)
