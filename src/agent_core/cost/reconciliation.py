"""Reconciliation of one period (D 12.4, design A09; U03). Pure; integer micro
units of one currency.

A period passes only when all three hold:
- no unexplained difference (``unexplained_diff = 0``): any unexplained amount
  fails, whatever its size; it is never hidden in the tolerance;
- the absolute value of the sum of the explained differences is within the
  tolerance: the larger of a floor and a share of the reconciled amount;
- the actual bill is within the approved cap.

The tolerance values are PROVISIONAL (D 12.4: 1.00 US dollar or 2 % of the
reconciled amount, the larger; the owner approves them). They are parameters;
the defaults below are those candidates in micro units. In Phase 1-2 the
currency is XTU (synthetic), so the floor is a synthetic stand-in.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from agent_core.types.cost import LedgerEntryView

MAX_INT64: Final = 2**63 - 1
PROVISIONAL_FLOOR_MICRO: Final = 1_000_000  # 1.00 of the currency (D 12.4, PROVISIONAL)
PROVISIONAL_RATE_BP: Final = 200  # 2 % in basis points (D 12.4, PROVISIONAL)


def _int(value: object, name: str, *, signed: bool = False) -> int:
    low = -MAX_INT64 if signed else 0
    if type(value) is not int or not low <= value <= MAX_INT64:
        raise ValueError(f"{name} is a {'' if signed else 'non-negative '}64-bit integer")
    return value


@dataclass(frozen=True)
class Tolerance:
    floor_micro: int = PROVISIONAL_FLOOR_MICRO
    rate_bp: int = PROVISIONAL_RATE_BP  # of the reconciled amount, in 1/10,000

    def __post_init__(self) -> None:
        _int(self.floor_micro, "floor_micro")
        if _int(self.rate_bp, "rate_bp") > 10_000:
            raise ValueError("rate_bp is at most 10,000 (100 %)")

    def of(self, reconciled_micro: int) -> int:
        """The larger of the floor and the share (rounded down: never wider)."""
        share = _int(reconciled_micro, "reconciled_micro") * self.rate_bp // 10_000
        return max(self.floor_micro, share)


@dataclass(frozen=True)
class PeriodFigures:
    reconciled_micro: int  # the amount reconciled in the period
    explained_micro: tuple[int, ...]  # each explained difference, signed
    unexplained_micro: tuple[int, ...]  # each unexplained difference
    billed_micro: int  # the actual bill
    approved_cap_micro: int  # the approved cap

    def __post_init__(self) -> None:
        _int(self.reconciled_micro, "reconciled_micro")
        _int(self.billed_micro, "billed_micro")
        _int(self.approved_cap_micro, "approved_cap_micro")
        if type(self.explained_micro) is not tuple or type(self.unexplained_micro) is not tuple:
            raise ValueError("the differences are tuples")
        for d in (*self.explained_micro, *self.unexplained_micro):
            _int(d, "a difference", signed=True)


@dataclass(frozen=True)
class ReconciliationResult:
    passed: bool
    reasons: tuple[
        str, ...
    ]  # UNEXPLAINED_DIFFERENCE, EXPLAINED_ABOVE_TOLERANCE, ABOVE_APPROVED_CAP
    explained_total_micro: int
    unexplained_count: int
    tolerance_micro: int


def check_period(
    figures: PeriodFigures, tolerance: Tolerance | None = None
) -> ReconciliationResult:
    if type(figures) is not PeriodFigures:
        raise ValueError("figures are PeriodFigures")
    tol = Tolerance() if tolerance is None else tolerance
    allowed = tol.of(figures.reconciled_micro)
    explained = sum(figures.explained_micro)
    unexplained = [d for d in figures.unexplained_micro if d != 0]
    reasons: list[str] = []
    if unexplained:
        reasons.append("UNEXPLAINED_DIFFERENCE")
    if abs(explained) > allowed:
        reasons.append("EXPLAINED_ABOVE_TOLERANCE")
    if figures.billed_micro > figures.approved_cap_micro:
        reasons.append("ABOVE_APPROVED_CAP")
    return ReconciliationResult(
        passed=not reasons,
        reasons=tuple(reasons),
        explained_total_micro=explained,
        unexplained_count=len(unexplained),
        tolerance_micro=allowed,
    )


def ledger_differences(
    entries: Iterable[LedgerEntryView],
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """(explained, unexplained) differences from ledger entries: a CORRECTION is
    an explained difference, an UNEXPLAINED is an unexplained one."""
    explained: list[int] = []
    unexplained: list[int] = []
    for e in entries:
        if type(e) is not LedgerEntryView:
            raise ValueError("entries are LedgerEntryView")
        if e.kind == "CORRECTION":
            explained.append(e.delta_micro)
        elif e.kind == "UNEXPLAINED":
            unexplained.append(e.delta_micro)
    return tuple(explained), tuple(unexplained)
