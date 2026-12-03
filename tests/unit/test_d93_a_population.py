"""D93-A (D92-01, MEDIUM): C4 consumes ONE bounded snapshot of its population.

D92 (static): ``verify_diagnostic_bytes`` checked ``len(required) <=
max_required`` in the argument check and copied ``tuple(required)`` later,
as two separate operations. A valid built-in ``list`` that grows between
them is consumed with more than ``max_required`` observations, and the
items that were validated are not necessarily the items that are judged.

The window is reproduced deterministically by running a mutation right
after the argument check returns (where a concurrent writer could run).

Contract now: ``required`` (``None``, an exact ``list`` or an exact
``tuple``) is acquired ONCE, by one slice of at most ``max_required + 1``
elements, inside the argument check; more than ``max_required`` acquired
elements is the ``rejected:`` verdict; the element checks and the judgment
use that same immutable tuple only. Later changes to the caller's list do
not affect the verdict. The snapshot is bounded, not a guarantee of
atomicity against arbitrary concurrent modification: what a concurrent
writer changes while the call runs is either in the copy or not. A caller
that needs a coherent population identity passes an immutable ``tuple`` (of
the frozen ``RequiredObservation`` elements) and does not mutate it.
"""

from __future__ import annotations

import importlib
import threading
import tracemalloc
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import diagnostic as dg
from agent_core_supervisor.diagnostic import DiagnosticVerdict, RequiredObservation

_d91c: Any = importlib.import_module("test_d91_c_diagnostic_inputs")
_bytes: Callable[..., DiagnosticVerdict] = _d91c._bytes
_files: Callable[[Path], tuple[bytes, bytes]] = _d91c._files
_write: Callable[[Path], Path] = _d91c._write
REQ: list[RequiredObservation] = _d91c.REQ
NEVER = RequiredObservation("removal", "never-observed", None)
EXCEEDS = "rejected: the required inventory exceeds 1 observations"


@pytest.fixture
def evidence(tmp_path: Path) -> tuple[bytes, bytes]:
    return _files(_write(tmp_path))


@contextmanager
def _after_argument_check(
    monkeypatch: pytest.MonkeyPatch, mutate: Callable[[], None]
) -> Iterator[None]:
    """Run ``mutate`` right after the argument check returns: the window in
    which another thread could change the caller's list."""
    real: Callable[..., Any] = dg._rejected

    def checked(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        mutate()
        return result

    monkeypatch.setattr(dg, "_rejected", checked)
    try:
        yield
    finally:
        monkeypatch.setattr(dg, "_rejected", real)


@contextmanager
def _judged(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int | None]]:
    """The population sizes the judgment received."""
    real: Callable[..., Any] = dg._judge
    sizes: list[int | None] = []

    def judge(*args: Any, **kwargs: Any) -> Any:
        items = args[5]  # _judge(lines, head, partial, record_id, scope, items, ...)
        sizes.append(None if items is None else len(items))
        return real(*args, **kwargs)

    monkeypatch.setattr(dg, "_judge", judge)
    try:
        yield sizes
    finally:
        monkeypatch.setattr(dg, "_judge", real)


def test_d93_a_the_effective_uid_is_recorded() -> None:
    import os

    print(f"\nD93-A euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d93_a_the_exact_maximum_and_one_over(evidence: tuple[bytes, bytes]) -> None:
    data, head = evidence
    assert _bytes(data, head, required=list(REQ), max_required=1).complete
    assert _bytes(data, head, required=tuple(REQ), max_required=1).complete
    over = _bytes(data, head, required=[*REQ, NEVER], max_required=1)
    assert (over.complete, over.problems) == (False, (EXCEEDS,))


def test_d93_a_growth_after_the_check_is_not_consumed(
    evidence: tuple[bytes, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The D92-01 reproduction: the list passes the bound (1 element), then
    grows (2 elements) before the copy. Consuming the grown list would judge
    two observations against ``max_required=1``."""
    data, head = evidence
    population = list(REQ)
    window = _after_argument_check(monkeypatch, lambda: population.append(NEVER))
    with window, _judged(monkeypatch) as sizes:
        verdict = _bytes(data, head, required=population, max_required=1)
    assert len(population) == 2  # the caller's list did grow
    assert sizes == [1], f"the judgment received {sizes} observations (bound 1)"
    assert verdict.complete, verdict.problems  # the verdict of the acquired snapshot


def test_d93_a_shrinkage_after_the_check_is_not_seen(
    evidence: tuple[bytes, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, head = evidence
    population = list(REQ)
    window = _after_argument_check(monkeypatch, population.clear)
    with window, _judged(monkeypatch) as sizes:
        verdict = _bytes(data, head, required=population, max_required=1)
    assert population == []
    assert sizes == [1]
    assert verdict.complete, verdict.problems


def test_d93_a_replacement_after_the_check_is_not_seen(
    evidence: tuple[bytes, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The element that was acquired is the element that is checked and
    judged: a later replacement in the caller's list is not."""
    data, head = evidence
    population: list[Any] = list(REQ)

    def replace() -> None:
        population[0] = "not an observation"

    with _after_argument_check(monkeypatch, replace):
        verdict = _bytes(data, head, required=population, max_required=1)
    assert verdict.complete, verdict.problems


def test_d93_a_invalid_elements_in_the_snapshot_are_rejected(
    evidence: tuple[bytes, bytes],
) -> None:
    data, head = evidence
    verdict = _bytes(data, head, required=[REQ[0], "x"], max_required=2)
    assert verdict.problems == ("rejected: required[1] must be a RequiredObservation",)
    # an element beyond the bound is never examined: the bound rejects first
    verdict = _bytes(data, head, required=[REQ[0], "x"], max_required=1)
    assert verdict.problems == (EXCEEDS,)


@pytest.mark.parametrize("empty", [[], ()])
def test_d93_a_an_empty_population_keeps_its_meaning(
    evidence: tuple[bytes, bytes], empty: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, head = evidence
    with _judged(monkeypatch) as sizes:
        got = _bytes(data, head, required=empty, max_required=1)
        none = _bytes(data, head, required=None, max_required=1)
    assert sizes == [0, None]
    assert (got.complete, got.problems) == (
        _d91c._bytes(data, head, required=[], max_required=64).complete,
        _d91c._bytes(data, head, required=[], max_required=64).problems,
    )
    assert none.complete == _bytes(data, head, required=None).complete


def test_d93_a_the_acquisition_is_bounded(evidence: tuple[bytes, bytes]) -> None:
    """A large population is rejected after acquiring at most
    ``max_required + 1`` references (no copy of the whole list)."""
    data, head = evidence
    population = [REQ[0]] * 50_000
    tracemalloc.start()
    try:
        verdict = _bytes(data, head, required=population, max_required=3)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert verdict.problems == ("rejected: the required inventory exceeds 3 observations",)
    assert peak < 64 << 10, peak  # a copy of 50 000 references would be ~400 KiB


def test_d93_a_concurrent_mutation_never_exceeds_the_bound(
    evidence: tuple[bytes, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer thread grows and shrinks the list while it is verified.
    Whatever the interleaving, the judgment never receives more than the
    bound, and every verdict is either the bound rejection or a judgment
    of an acquired snapshot (no exception)."""
    data, head = evidence
    population = list(REQ)
    stop = threading.Event()

    def writer() -> None:
        while not stop.is_set():
            population.append(NEVER)
            del population[1:]

    thread = threading.Thread(target=writer, daemon=True)
    with _judged(monkeypatch) as sizes:
        thread.start()
        try:
            verdicts = [_bytes(data, head, required=population, max_required=1) for _ in range(300)]
        finally:
            stop.set()
            thread.join(10)
    assert not thread.is_alive()
    assert all(size is not None and size <= 1 for size in sizes), sizes
    for verdict in verdicts:
        assert verdict.complete or verdict.problems == (EXCEEDS,), verdict.problems
