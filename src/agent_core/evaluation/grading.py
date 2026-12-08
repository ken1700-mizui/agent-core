"""U15a (U13 decision 5): the hidden tests are checked at their use.

A grader adapter gets the hidden tests from the owner's store and calls
``verified_hidden_tests`` right before it puts them into the grading sandbox,
with the very bytes it will use: their digest must be the frozen manifest's
``hidden_tests_ref`` (``catalog.hidden_tests_digest``; an empty content is
refused). No reading again between the check and the use. The content is never
written to a record: ``grading_evidence_ref`` binds the reference only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Protocol

from agent_core.catalog import CatalogError, CatalogTamperedError, hidden_tests_digest
from agent_core.types.values import Digest

_DOMAIN = b"agent-core/grading-evidence/v1\x00"


class HiddenTestsSource(Protocol):
    """The owner's store of hidden tests (outside the public repository)."""

    def hidden_tests(self, task_key: str) -> bytes: ...


def verified_hidden_tests(source: HiddenTestsSource, task_key: str, hidden_tests_ref: str) -> bytes:
    """The bytes to put into the grading sandbox, after their digest is checked."""
    content = source.hidden_tests(task_key)
    try:
        digest = hidden_tests_digest(content)
    except CatalogError as exc:
        raise CatalogTamperedError(f"the hidden tests of task {task_key}: {exc}") from None
    if not hmac.compare_digest(digest, hidden_tests_ref):
        raise CatalogTamperedError(f"the hidden tests of task {task_key} are not the named ones")
    return content


def grading_evidence_ref(
    *,
    trial_id: str,
    task_ref: str,
    artifact_hash: str,
    hidden_tests_ref: str,
    grader_version: str,
    points: int,
    max_points: int,
) -> Digest:
    """The ``ScoreRecord.evidence_ref`` of a grading: references and the result,
    never the hidden tests' content."""
    body = {
        "trial_id": trial_id,
        "task_ref": task_ref,
        "artifact_hash": artifact_hash,
        "hidden_tests_ref": hidden_tests_ref,
        "grader_version": grader_version,
        "points": points,
        "max_points": max_points,
    }
    data = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return "sha256:" + hashlib.sha256(_DOMAIN + data).hexdigest()
