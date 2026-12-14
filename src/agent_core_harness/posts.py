"""A draft post and the request it becomes on each platform.

The body is the platform's JSON (the Fake Threads and Instagram behind the PEP read it):
Threads takes ``text``, Instagram ``caption`` and ``image_ref``. The text a reader sees is
the draft's text, then its hashtags on a line of their own. Character and hashtag limits
are this skeleton's values (Threads 500 characters, Instagram 2,200 and 30 hashtags; not
checked against the platforms' current documents, which this session does not read).

S5 (P141 note 5): a draft with records (its check, the tips it quotes) carries their hash
(``check_sha256``, ``tips.records_sha256``) in its body: the approval binds the body, so
a record changed after the approval makes another request, refused before the send. A
draft without records keeps the body it had.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from agent_core_harness.accounts import Account, Platform
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.tips import Verification, records_sha256

PATHS: dict[Platform, str] = {
    Platform.THREADS: "/v1/threads/posts",
    Platform.INSTAGRAM: "/v1/instagram/media",
}
MAX_CHARS: dict[Platform, int] = {
    Platform.THREADS: 500,
    Platform.INSTAGRAM: 2200,
    Platform.NOTE: 20000,
}
MAX_HASHTAGS: dict[Platform, int] = {
    Platform.THREADS: 1,
    Platform.INSTAGRAM: 30,
    Platform.NOTE: 10,
}
JSON_TYPE = "application/json"


@dataclass(frozen=True)
class Draft:
    account_id: str
    text: str
    hashtags: tuple[str, ...] = ()
    image_refs: tuple[str, ...] = ()
    title: str | None = None
    # S4: the record of the tip's check, the records of the tips a paid article quotes,
    # and the free-and-paid pair the draft belongs to (none of them is sent)
    verification: Verification | None = None
    quotes: tuple[Verification, ...] = ()
    pair_id: str | None = None

    def full_text(self) -> str:
        if not self.hashtags:
            return self.text
        return self.text + "\n" + " ".join(self.hashtags)


def path_for(account: Account) -> str:
    path = PATHS.get(account.platform)
    if path is None:
        raise HarnessRefusedError("MANUAL_ONLY")  # note: pasted by hand, never sent
    return path


def post_body(account: Account, draft: Draft) -> bytes:
    """The request body of ``draft`` for ``account``'s platform."""
    if draft.account_id != account.account_id:
        raise HarnessRefusedError("ACCOUNT_MISMATCH")
    document: dict[str, object]
    if account.platform is Platform.THREADS:
        document = {"account_id": account.account_id, "text": draft.full_text()}
    elif account.platform is Platform.INSTAGRAM:
        document = {
            "account_id": account.account_id,
            "caption": draft.full_text(),
            "image_refs": list(draft.image_refs),
        }
    else:
        raise HarnessRefusedError("MANUAL_ONLY")
    check_sha256 = records_sha256(draft)
    if check_sha256 is not None:
        document["check_sha256"] = check_sha256
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
