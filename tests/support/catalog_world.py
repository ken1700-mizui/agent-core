"""Synthetic hidden tests for the dev Task Catalog (U06, C02 T12-F1, T25-F4).

The candidate set names no hidden tests (``hidden_tests_ref`` is None: they are
written at fixing). Tests that freeze a set write synthetic hidden tests here
and name them by their digest. Where the real hidden tests are kept is the
owner's decision; this is a stand-in for tests only.
"""

from __future__ import annotations

from agent_core import catalog as cat
from agent_core.types.catalog import DevTask, GradingMethod


def with_hidden_tests(tasks: tuple[DevTask, ...]) -> tuple[tuple[DevTask, ...], dict[str, bytes]]:
    """The tasks with synthetic hidden tests written for each HIDDEN_TESTS task
    and named by ``hidden_tests_ref``; the contents by task key."""
    contents: dict[str, bytes] = {}
    out = []
    for t in tasks:
        if t.grading.method is GradingMethod.HIDDEN_TESTS:
            content = f"synthetic hidden tests of {t.task_key}, test only\n".encode()
            contents[t.task_key] = content
            grading = t.grading.model_copy(
                update={"hidden_tests_ref": cat.hidden_tests_digest(content)}
            )
            t = t.model_copy(update={"grading": grading})
        out.append(t)
    return tuple(out), contents
