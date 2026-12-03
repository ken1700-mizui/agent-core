"""W28-C: a fake, in-memory ``MemoryPort`` (PROTOTYPE, provisional).

A synthetic stand-in for the DRAFT spec 6.2 interface (B2 ch. 8): the request
carries no scope, the scope is supplied by a synthetic runtime context, a scope
not issued by that context is refused, access to another scope's records is
refused, and results are non-authoritative references (D4). Fixed records,
no writes, no persistence, no disk, network or clock, no real user data. It
is not connected to any comparison (R-12) and the argument form is R-11's
open question, not a decision. A scope here is a synthetic label, not a grant.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol

STATUSES = frozenset({"ACTIVE", "TOMBSTONED"})
D4 = "D4_NON_AUTHORITATIVE"


class ScopeNotAuthorizedError(PermissionError):
    """The scope was not issued by the runtime context the memory trusts."""


class CrossScopeError(PermissionError):
    """A record of another scope was requested."""


def _hash(*parts: str) -> str:
    raw = "\x00".join(("agent-core/w28-prototype/fake-memory/v0", *parts))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class MemoryQueryRequest:
    """The request a caller (or a model) may shape. It has no scope (spec 6.2)."""

    query_text_ref: str
    task_features: tuple[str, ...]
    hints: tuple[str, ...]
    purpose: str
    budget_tokens: int
    k: int

    def __post_init__(self) -> None:
        for name in ("budget_tokens", "k"):
            value: object = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be an integer >= 1, got {value!r}")
        if not self.query_text_ref or not self.purpose:
            raise ValueError("a request needs a query reference and a purpose")


@dataclass(frozen=True, slots=True)
class AuthorizedScope:
    scope_id: str
    scope_hash: str


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    memory_id: str
    scope_id: str
    version: int
    status: str
    tags: frozenset[str]
    content_ref: str

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {sorted(STATUSES)}, got {self.status!r}")
        if not self.memory_id or not self.scope_id or not self.content_ref:
            raise ValueError("a record needs an id, a scope and a content reference")


@dataclass(frozen=True, slots=True)
class MemoryResultItem:
    memory_id: str
    version: int
    status: str
    score_breakdown: tuple[tuple[str, int], ...]
    content_ref: str  # a reference, never instructions
    authority: str = D4

    def as_dict(self) -> dict[str, object]:
        return {
            "memory_id": self.memory_id,
            "version": self.version,
            "status": self.status,
            "score_breakdown": [list(s) for s in self.score_breakdown],
            "content_ref": self.content_ref,
            "authority": self.authority,
        }


@dataclass(frozen=True, slots=True)
class MemoryQueryResult:
    request_id: str
    authorized_scope_hash: str
    store_seq: int
    results: tuple[MemoryResultItem, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "request_id": self.request_id,
            "authorized_scope_hash": self.authorized_scope_hash,
            "store_seq": self.store_seq,
            "results": [r.as_dict() for r in self.results],
        }


class MemoryPort(Protocol):
    def query(self, request: MemoryQueryRequest, scope: AuthorizedScope) -> MemoryQueryResult: ...


class SyntheticRuntimeContext:
    """Issues synthetic scopes. In the design the Runtime, not the model, supplies them."""

    def __init__(self, label: str) -> None:
        if not label.startswith("SYNTHETIC"):
            raise ValueError("a runtime context label must start with SYNTHETIC")
        self._label = label

    def authorize(self, task_ref: str) -> AuthorizedScope:
        scope_id = f"scope:{task_ref}"
        return AuthorizedScope(scope_id, _hash(self._label, scope_id))

    def issued(self, scope: AuthorizedScope) -> bool:
        return scope.scope_hash == _hash(self._label, scope.scope_id)


class FakeMemory:
    """Deterministic, read-only, in memory. Satisfies ``MemoryPort``."""

    def __init__(self, records: tuple[MemoryRecord, ...], context: SyntheticRuntimeContext) -> None:
        ids = [r.memory_id for r in records]
        if len(set(ids)) != len(ids):
            raise ValueError("memory ids must be unique")
        self._records = {r.memory_id: r for r in records}
        self._context = context

    def _check(self, scope: AuthorizedScope) -> None:
        if not self._context.issued(scope):
            raise ScopeNotAuthorizedError(
                f"{scope.scope_id} was not issued by this runtime context"
            )

    def _own(self, memory_id: str, scope: AuthorizedScope) -> MemoryRecord:
        record = self._records.get(memory_id)
        if record is None:
            raise KeyError(memory_id)
        if record.scope_id != scope.scope_id:
            raise CrossScopeError(f"{memory_id} belongs to another scope")
        return record

    def _item(self, record: MemoryRecord, score: tuple[tuple[str, int], ...]) -> MemoryResultItem:
        return MemoryResultItem(
            record.memory_id, record.version, record.status, score, record.content_ref
        )

    def get(self, memory_id: str, scope: AuthorizedScope) -> MemoryResultItem:
        self._check(scope)
        return self._item(self._own(memory_id, scope), ())

    def query(self, request: MemoryQueryRequest, scope: AuthorizedScope) -> MemoryQueryResult:
        self._check(scope)
        for hint in request.hints:
            if hint.startswith("memory:"):
                self._own(hint.removeprefix("memory:"), scope)
        features = set(request.task_features)
        scored = []
        for record in self._records.values():
            if record.scope_id != scope.scope_id or record.status != "ACTIVE":
                continue
            overlap = len(features & record.tags)
            if overlap:
                scored.append((-overlap, record.memory_id, record))
        scored.sort(key=lambda s: (s[0], s[1]))
        results = tuple(
            self._item(r, (("feature_overlap", -neg),)) for neg, _, r in scored[: request.k]
        )
        request_id = _hash(
            scope.scope_hash,
            request.query_text_ref,
            ",".join(request.task_features),
            ",".join(request.hints),
            request.purpose,
            str(request.budget_tokens),
            str(request.k),
        )
        return MemoryQueryResult(request_id, scope.scope_hash, len(self._records), results)
