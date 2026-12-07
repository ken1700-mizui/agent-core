"""D118: a sandbox double whose Docker calls can hang (P115-N1/N3 tests).

``costs[(method, receipt or None)] = ms``: that call fails (a Docker timeout)
after taking ``ms`` of the broker's clock (or of real time), cut short by an
active ``time_limit`` -- what the Docker client does since D118 (P115-N2): the
limit bounds the whole call. Every call is logged as
``(method, receipt, at, limit, grace_ms)`` (``limit``: what was left of the
time limit, ``None`` without one).

``script[(method, receipt)] = [(ok, ms), ...]``: the next calls of that method
for that receipt, in order, before ``costs`` apply: each takes ``ms`` and then
succeeds (``ok``) or fails; cut short by the time limit, it fails.

D120 (P118 #2): ``create``, ``start_created`` and ``pid_of`` (the START path)
are such calls too.
D121 (P119 #1): ``discard`` (a created container that never started) too.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from agent_core.types.ids import ReceiptId
from agent_core.types.sandbox import Containment
from agent_core_broker.docker_api import DockerError
from agent_core_broker.fake import FakeSandbox

TIMEOUT = DockerError("the Docker daemon is not reachable: TimeoutError")


class RealClock:
    def monotonic_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000


@dataclass
class SlowSandbox(FakeSandbox):
    clock: Any = None
    real_time: bool = False
    costs: dict[tuple[str, Any], float] = field(default_factory=dict)
    script: dict[tuple[str, Any], list[tuple[bool, float]]] = field(default_factory=dict)
    limit_end: float | None = None
    log: list[tuple[str, Any, float, float | None, int | None]] = field(default_factory=list)

    def _now(self) -> float:
        return time.monotonic() * 1000 if self.real_time else float(self.clock.now)

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        outer = self.limit_end
        end = self._now() + max(0.0, seconds) * 1000
        self.limit_end = end if outer is None else min(outer, end)
        try:
            yield
        finally:
            self.limit_end = outer

    def _call(self, method: str, receipt: Any, grace_ms: int | None = None) -> None:
        now = self._now()
        limit = None if self.limit_end is None else self.limit_end - now
        self.log.append((method, receipt, now, limit, grace_ms))
        if limit is not None and limit <= 0:
            raise DockerError("the time limit of the call is spent")
        queue = self.script.get((method, receipt))
        if queue:
            ok, cost = queue.pop(0)
            self._take(cost if limit is None else min(cost, limit))
            if ok and (limit is None or cost <= limit):
                return
            raise TIMEOUT
        fixed = self.costs.get((method, receipt), self.costs.get((method, None)))
        if fixed is None:
            return
        self._take(fixed if limit is None else min(fixed, limit))
        raise TIMEOUT

    def _take(self, cost: float) -> None:
        if self.real_time:
            time.sleep(cost / 1000)
        else:
            self.clock.now += round(cost)

    def observe(self, receipt_id: ReceiptId) -> Any:
        self._call("observe", receipt_id)
        return super().observe(receipt_id)

    def stop(self, receipt_id: ReceiptId, grace_ms: int) -> bool:
        self._call("stop", receipt_id, grace_ms)
        return super().stop(receipt_id, grace_ms)

    def reap(self, receipt_id: ReceiptId) -> None:
        self._call("reap", receipt_id)
        super().reap(receipt_id)

    # D120 (P118 #2): the START path's own backend calls hang like the others.
    def create(self, receipt_id: ReceiptId, ref: str, deadline_ms: int, **extra: Any) -> str:
        self._call("create", receipt_id)
        return super().create(receipt_id, ref, deadline_ms, **extra)

    def start_created(self, receipt_id: ReceiptId) -> Containment:
        self._call("start_created", receipt_id)
        return super().start_created(receipt_id)

    def pid_of(self, receipt_id: ReceiptId) -> int | None:
        self._call("pid_of", receipt_id)
        return super().pid_of(receipt_id)

    # D121 (P119 #1): the discard of a created container that never started
    # (Docker: an inspect and a DELETE) hangs like the others.
    def discard(self, receipt_id: ReceiptId) -> None:
        self._call("discard", receipt_id)
        super().discard(receipt_id)

    def calls(self, method: str, receipt: Any = None) -> list[tuple[float, float | None, Any]]:
        """``(at, limit, grace_ms)`` of every call of ``method`` (to ``receipt``)."""
        return [
            (at, limit, grace)
            for m, r, at, limit, grace in self.log
            if m == method and (receipt is None or r == receipt)
        ]
