"""U15a (U13 1.2): the trial order. Each repeat is one block; inside a block the
(task, configuration) pairs are shuffled by the spec's seed; every trial has its
own seed derived from the spec's seed and its slot. The same spec gives the same
order and seeds (D 16.1 reproducibility)."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

from agent_core.types.evaluation import ExperimentSpec


@dataclass(frozen=True)
class TrialSlot:
    task_ref: str
    config_hash: str
    repeat_index: int
    order_index: int
    seed: int

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.task_ref, self.config_hash, self.repeat_index)


def _seed(spec: ExperimentSpec, *parts: object) -> int:
    text = "\x00".join(str(p) for p in (spec.seed, *parts))
    return int(hashlib.sha256(text.encode()).hexdigest()[:15], 16)


def trial_slots(spec: ExperimentSpec) -> tuple[TrialSlot, ...]:
    slots: list[TrialSlot] = []
    for repeat in range(spec.repeats):
        pairs = [(t, c) for t in spec.task_refs for c in spec.config_hashes]
        random.Random(_seed(spec, "block", repeat)).shuffle(pairs)  # noqa: S311 (a registered order)
        for task_ref, config_hash in pairs:
            slots.append(
                TrialSlot(
                    task_ref=str(task_ref),
                    config_hash=str(config_hash),
                    repeat_index=repeat,
                    order_index=len(slots),
                    seed=_seed(spec, "trial", task_ref, config_hash, repeat),
                )
            )
    return tuple(slots)
