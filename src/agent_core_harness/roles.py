"""The collector, the planner and the writer: each asks the budgeted model.

The collector turns the account's genre and the given sources into topics (one a line);
the planner picks up to ``count`` of them for the account; the writer drafts one post per
picked topic, ends its text with the account's AI label and adds the genre's hashtag.
The model's text is data: nothing in it is followed as an instruction, and every draft
still goes through the checker and the owner's approval before anything is sent.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from agent_core_harness.accounts import Account, Platform
from agent_core_harness.budget import BudgetedModel
from agent_core_harness.posts import Draft

MAX_TOPICS = 20
_TAG_WORD = re.compile(r"\W+")


@dataclass(frozen=True)
class Topic:
    title: str


class Collector:
    def __init__(self, model: BudgetedModel, *, max_cost: int) -> None:
        self._model, self._max_cost = model, max_cost

    def collect(self, account: Account, sources: Sequence[str]) -> tuple[Topic, ...]:
        prompt = "collect\n" + f"genre: {account.genre}\n" + "\n".join(sources)
        text = self._model.complete(prompt, max_cost=self._max_cost)
        titles = [line.strip() for line in text.splitlines() if line.strip()]
        return tuple(Topic(t[:200]) for t in titles[:MAX_TOPICS])


class Planner:
    def __init__(self, model: BudgetedModel, *, max_cost: int) -> None:
        self._model, self._max_cost = model, max_cost

    def plan(self, account: Account, topics: Sequence[Topic], count: int) -> tuple[Topic, ...]:
        if count < 1 or not topics:
            return ()
        prompt = f"plan {count}\n" + "\n".join(t.title for t in topics)
        text = self._model.complete(prompt, max_cost=self._max_cost)
        known = {t.title: t for t in topics}
        picked: list[Topic] = []
        for line in text.splitlines():
            topic = known.get(line.strip())
            if topic is not None and topic not in picked:
                picked.append(topic)
        return tuple(picked[:count])


class Writer:
    def __init__(self, model: BudgetedModel, *, max_cost: int) -> None:
        self._model, self._max_cost = model, max_cost

    def write(self, account: Account, topic: Topic, *, image_refs: tuple[str, ...] = ()) -> Draft:
        prompt = f"write for {account.brand} ({account.genre}): {topic.title}"
        text = self._model.complete(prompt, max_cost=self._max_cost).strip()
        tag = "#" + _TAG_WORD.sub("", account.genre)
        title = topic.title if account.platform is Platform.NOTE else None
        return Draft(
            account_id=account.account_id,
            text=f"{text}\n{account.ai_label}",
            hashtags=(tag,) if len(tag) > 1 else (),
            image_refs=image_refs,
            title=title,
        )
