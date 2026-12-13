"""Model calls on the spend ledger.

Each call is held first (``CALL_HOLD`` of its largest cost on the allocation of the
harness's model Run, which the send entrance started from the owner's spend approval),
then the model is asked, then a ``CHARGE`` records the real cost and settles the hold. A
call whose answer did not come, or came with a cost that is not a whole number within
the hold, is charged as unknown at its largest cost (nothing is counted below what may
have been spent). A stopped or recovering ledger refuses the hold, and so the call.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Protocol

from agent_core.spend.ledger import SpendLedger
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.stop import EmergencyStop


@dataclass(frozen=True)
class ModelAnswer:
    text: str
    cost: int


class ModelPort(Protocol):
    def complete(self, prompt: str, *, max_cost: int) -> ModelAnswer: ...


class BudgetedModel:
    def __init__(
        self,
        *,
        model: ModelPort,
        ledger: SpendLedger,
        alloc_id: str,
        month: str,
        stop: EmergencyStop,
        prefix: str = "sns-model",
    ) -> None:
        self._model = model
        self._ledger = ledger
        self._alloc_id = alloc_id
        self._month = month
        self._stop = stop
        self._prefix = prefix
        self._serial = 0
        self._lock = threading.Lock()

    def _charge(self, n: int, held: int, *, confirmed: int, pending: int, phase: str) -> None:
        """A CHARGE carries the allocation's sums: this call's held amount in the pending
        sum is replaced by ``pending`` and ``confirmed`` is added (as the entrance does)."""
        view = self._ledger.state().allocation(self._alloc_id)
        if view is None:
            raise HarnessRefusedError("UNKNOWN_ALLOCATION")
        self._ledger.charge(
            alloc_id=self._alloc_id,
            charge_id=f"{self._prefix}-{n}-{phase}",
            actual_confirmed=view.actual_confirmed + confirmed,
            pending_unknown=view.pending_unknown - held + pending,
        )

    def complete(self, prompt: str, *, max_cost: int) -> str:
        if type(max_cost) is not int or max_cost < 1:
            raise HarnessRefusedError("BAD_COST")
        self._stop.check()
        with self._lock:
            self._serial += 1
            n = self._serial
            self._ledger.hold_call(
                alloc_id=self._alloc_id,
                hold_id=f"{self._prefix}-{n}",
                month=self._month,
                amount=max_cost,
            )
            try:
                answer = self._model.complete(prompt, max_cost=max_cost)
            except BaseException:
                self._charge(n, max_cost, confirmed=0, pending=max_cost, phase="unknown")
                raise
            cost = answer.cost
            if type(cost) is not int or not 0 <= cost <= max_cost:
                self._charge(n, max_cost, confirmed=0, pending=max_cost, phase="unknown")
                raise HarnessRefusedError("MODEL_COST")
            self._charge(n, max_cost, confirmed=cost, pending=0, phase="answered")
            return answer.text
