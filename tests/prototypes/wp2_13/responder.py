"""W27: a deterministic SYNTHETIC rule-based responder (PROTOTYPE, provisional).

A stand-in for the DRAFT spec 5.4 rule policy (2): a correct fix only when the
required information is in the context, and an error injected with a
probability fixed by the seed. It returns labels, never text or code; no model
is called and nothing is executed. It takes no configuration input, so every
configuration of a comparison sees the same policy (contract 4.3). The output
is NOT performance evidence. It uses no fault kinds (no new ``FakeFaultKind``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from typing import Any

DOMAIN = b"agent-core/w27-prototype/synthetic-responder/v0\x00"
SPACE = 2**256


class ResponseKind(StrEnum):
    CORRECT_FIX = "CORRECT_FIX"
    INCORRECT_FIX = "INCORRECT_FIX"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"


@dataclass(frozen=True, slots=True)
class SyntheticRequest:
    task_ref: str
    attempt: int
    context_facts: tuple[str, ...]
    required_fact: str

    def __post_init__(self) -> None:
        if not self.task_ref or not self.required_fact:
            raise ValueError("a request needs a task and a required fact")
        attempt: object = self.attempt
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 0:
            raise ValueError(f"attempt must be an integer >= 0, got {self.attempt!r}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_ref": self.task_ref,
            "attempt": self.attempt,
            "context_facts": list(self.context_facts),
            "required_fact": self.required_fact,
        }


def _digest(data: dict[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(DOMAIN + raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class SyntheticResponse:
    policy_ref: str
    error_rate: str
    seed: int
    request_digest: str
    kind: ResponseKind

    def as_dict(self) -> dict[str, Any]:
        return {
            "policy_ref": self.policy_ref,
            "error_rate": self.error_rate,
            "seed": self.seed,
            "request_digest": self.request_digest,
            "kind": str(self.kind),
        }


class SyntheticResponder:
    """Deterministic: the response is a function of (policy, error rate, seed, request)."""

    def __init__(self, policy_ref: str, error_rate: Fraction) -> None:
        if not policy_ref.startswith("model:synthetic-"):
            raise ValueError(f"policy_ref must name a synthetic rule policy, got {policy_ref!r}")
        rate: object = error_rate
        if isinstance(rate, bool) or not isinstance(rate, Fraction | int):
            raise ValueError(f"error_rate must be an exact Fraction, got {error_rate!r}")
        if not 0 <= rate <= 1:
            raise ValueError(f"error_rate must be within [0, 1], got {error_rate!r}")
        self._policy_ref = policy_ref
        self._error_rate = Fraction(rate)

    @property
    def policy_ref(self) -> str:
        return self._policy_ref

    @property
    def error_rate(self) -> Fraction:
        return self._error_rate

    def respond(self, seed: int, request: SyntheticRequest) -> SyntheticResponse:
        value: object = seed
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"seed must be an explicit integer >= 0, got {seed!r}")
        request_digest = _digest(request.as_dict())
        if request.required_fact not in request.context_facts:
            kind = ResponseKind.NEEDS_INFORMATION
        else:
            draw = hashlib.sha256(
                DOMAIN + f"{self._policy_ref}\x00{seed}\x00{request_digest}".encode()
            ).digest()
            wrong = Fraction(int.from_bytes(draw, "big"), SPACE) < self._error_rate
            kind = ResponseKind.INCORRECT_FIX if wrong else ResponseKind.CORRECT_FIX
        return SyntheticResponse(
            self._policy_ref, str(self._error_rate), seed, request_digest, kind
        )
