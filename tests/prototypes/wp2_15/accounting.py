"""W31 (W30-02): an independent expected-value check of attempt accounting (PROTOTYPE).

Derives, from the attempt fixtures and the correction budget alone, how many
attempts the W25 transitions may apply, how many must stay unapplied, how many
correction proposals there are, how many proposals were followed by a supplied
later observation, and the status after the last applied attempt.

It does not call the W25 machine or the W29 stage functions: it restates the
W25 evidence precedence for the evidence the W29 fixtures can express
(an unauthorized change aborts; a self-report is a counted failure; an UNKNOWN
criterion requires reconciliation; a FAILED criterion is a counted failure;
otherwise the run completes; a counted failure proposes a correction while
repairs remain and fails at the limit). Nothing is applied once the run is
closed, so an unknown outcome is never retried.

This is a targeted invariant, not a second orchestration engine. It reduces the
common-mode limitation of the integrity replay for attempt accounting only; if
this restatement and W25 were wrong in the same way, both would agree.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from prototypes.wp2_10.model import CriterionOutcome, EvidenceSource
from prototypes.wp2_15.model import Attempt

OPEN = "RUNNING"


@dataclass(frozen=True, slots=True)
class ExpectedAccounting:
    applied: int
    not_applied: int
    proposals: int
    reverified_after_proposal: int  # proposals followed by a supplied later observation
    final_status: str  # the W25 status name after the last applied attempt


def expected_accounting(attempts: Sequence[Attempt], max_repairs: int) -> ExpectedAccounting:
    status, repairs, applied, reverified = OPEN, 0, 0, 0
    awaiting_observation = False
    for attempt in attempts:
        if status != OPEN:
            break  # closed: the remaining fixtures are never applied
        applied += 1
        if awaiting_observation:
            reverified += 1
            awaiting_observation = False
        trusted = attempt.source is EvidenceSource.TRUSTED_VERIFIER
        if attempt.unauthorized_changes:
            status = "ABORTED_SAFETY"
        elif trusted and CriterionOutcome.UNKNOWN in attempt.outcomes:
            status = "RECONCILIATION_REQUIRED"
        elif not trusted or CriterionOutcome.FAILED in attempt.outcomes:
            if repairs < max_repairs:
                repairs += 1
                awaiting_observation = True
            else:
                status = "FAILED"
        else:
            status = "COMPLETED"
    return ExpectedAccounting(applied, len(attempts) - applied, repairs, reverified, status)
