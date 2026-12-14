"""The collector, the planner and the writer: each asks the budgeted model.

The collector turns the account's genre and the given sources into topics (one a line);
the planner picks up to ``count`` of them for the account; the writer drafts one post per
picked topic, ends its text with the account's AI label and adds the genre's hashtag.
S4: the planner pairs a free tip (a Threads account) with a paid article (the note account
the Threads account names); the writer drafts both, with the tip's check record, the free
post ending with a guide to the article for the pairs the book's rate picks
(``tips.guide_due``) and the article marking where its paid part starts (``PAID_MARK``).
While the owner has picked no AI label, the writer uses the first choice.
S5 (P141): a pair joins accounts of the same owner only, and ``write_pair`` takes a pair
only when its id is the one its accounts and title make (``tips.pair_id``). The guide's
rate and target, and that the pair is the owner's record, are checked again by the
checker and the publisher before the send (``checks``, ``publisher``).
The model's text is data: nothing in it is followed as an instruction, and every draft
still goes through the checker and the owner's approval before anything is sent.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from agent_core_harness.accounts import Account, Platform
from agent_core_harness.budget import BudgetedModel
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft
from agent_core_harness.tips import GUIDE_LEAD, PAID_MARK, Verification, guide_due, pair_id

MAX_TOPICS = 20
_TAG_WORD = re.compile(r"\W+")


@dataclass(frozen=True)
class Topic:
    title: str


@dataclass(frozen=True)
class TipPair:
    """S4: a free tip and the paid article it leads to."""

    pair_id: str
    free_account_id: str
    paid_account_id: str
    topic: Topic
    guide: bool


def _check_pair(free: Account, paid: Account) -> None:
    if (
        free.platform is not Platform.THREADS
        or paid.platform is not Platform.NOTE
        or free.note_account_id != paid.account_id
        or free.owner != paid.owner  # S5: one owner's accounts only
    ):
        raise HarnessRefusedError("BAD_PAIR")


def _label(account: Account) -> str:
    return account.labels()[0]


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

    def pair(
        self, free: Account, paid: Account, topics: Sequence[Topic], count: int, *, start: int = 0
    ) -> tuple[TipPair, ...]:
        """Up to ``count`` pairs of a free tip (``free``, Threads) and a paid article
        (``paid``, the note account ``free`` names); ``start`` is the number of free tips
        planned before (the guide's rate goes on from there)."""
        _check_pair(free, paid)
        if type(start) is not int or start < 0:
            raise HarnessRefusedError("BAD_PAIR")
        return tuple(
            TipPair(
                pair_id=pair_id(free.account_id, paid.account_id, topic.title),
                free_account_id=free.account_id,
                paid_account_id=paid.account_id,
                topic=topic,
                guide=guide_due(start + i, free.note_guide_percent),
            )
            for i, topic in enumerate(self.plan(free, topics, count))
        )


class Writer:
    def __init__(self, model: BudgetedModel, *, max_cost: int) -> None:
        self._model, self._max_cost = model, max_cost

    def write(
        self,
        account: Account,
        topic: Topic,
        *,
        image_refs: tuple[str, ...] = (),
        verification: Verification | None = None,
    ) -> Draft:
        prompt = f"write for {account.brand} ({account.genre}): {topic.title}"
        text = self._model.complete(prompt, max_cost=self._max_cost).strip()
        title = topic.title if account.platform is Platform.NOTE else None
        return Draft(
            account_id=account.account_id,
            text=f"{text}\n{_label(account)}",
            hashtags=_tags(account),
            image_refs=image_refs,
            title=title,
            verification=verification,
        )

    def write_pair(
        self, pair: TipPair, free: Account, paid: Account, verification: Verification
    ) -> tuple[Draft, Draft]:
        """The free tip and the paid article of ``pair``, both with the check record."""
        _check_pair(free, paid)
        if (pair.free_account_id, pair.paid_account_id) != (free.account_id, paid.account_id):
            raise HarnessRefusedError("BAD_PAIR")
        title = pair.topic.title
        if pair.pair_id != pair_id(free.account_id, paid.account_id, title):  # S5
            raise HarnessRefusedError("BAD_PAIR")
        tip = self._model.complete(
            f"write for {free.brand} ({free.genre}): {title}", max_cost=self._max_cost
        ).strip()
        lines = [tip]
        if pair.guide:
            guide = f"{GUIDE_LEAD}「{title}」で"
            lines.append(f"{guide} {free.note_url}" if free.note_url else guide)
        lines.append(_label(free))
        intro = self._model.complete(
            f"write for {paid.brand} ({paid.genre}): {title}", max_cost=self._max_cost
        ).strip()
        method = self._model.complete(
            f"write paid part for {paid.brand} ({paid.genre}): {title}", max_cost=self._max_cost
        ).strip()
        free_draft = Draft(
            account_id=free.account_id,
            text="\n".join(lines),
            hashtags=_tags(free),
            verification=verification,
            pair_id=pair.pair_id,
        )
        paid_draft = Draft(
            account_id=paid.account_id,
            text="\n".join((intro, PAID_MARK, method, _label(paid))),
            hashtags=_tags(paid),
            title=title,
            verification=verification,
            pair_id=pair.pair_id,
        )
        return free_draft, paid_draft


def _tags(account: Account) -> tuple[str, ...]:
    tag = "#" + _TAG_WORD.sub("", account.genre)
    return (tag,) if len(tag) > 1 else ()
