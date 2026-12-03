"""W28-C: constructed synthetic behavior of a context-strategy reference (PROTOTYPE).

The view of a synthetic history that a context strategy gives. Deterministic,
small and hand-written: it exists so that exactly one selected feature changes
what the synthetic responder sees. It is NOT Context v1, NOT a truncation
policy, and a difference it produces is constructed, not evidence that one
real strategy is better than another.
"""

from __future__ import annotations

from collections.abc import Callable

WINDOW = 2  # synthetic: the number of most recent items both strategies keep


class UnsupportedBehaviorError(ValueError):
    """The reference has no synthetic behavior; nothing is defaulted."""


def _recent(history: tuple[str, ...]) -> tuple[str, ...]:
    return history[-WINDOW:] if WINDOW else ()


def _pinned_facts(history: tuple[str, ...]) -> tuple[str, ...]:
    """Keeps every ``fact:`` item (pinned) and the most recent items, in order."""
    recent_start = max(len(history) - WINDOW, 0)
    return tuple(
        item for i, item in enumerate(history) if item.startswith("fact:") or i >= recent_start
    )


BEHAVIORS: dict[str, Callable[[tuple[str, ...]], tuple[str, ...]]] = {
    "context:v1-synthetic@0.0.0": _pinned_facts,
    "context:truncate-oldest@0.0.0": _recent,
}


def context_view(strategy_ref: str, history: tuple[str, ...]) -> tuple[str, ...]:
    behavior = BEHAVIORS.get(strategy_ref)
    if behavior is None:
        raise UnsupportedBehaviorError(f"{strategy_ref!r} has no synthetic context behavior")
    return behavior(tuple(history))
