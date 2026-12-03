"""D91-C: C4's input and resource contract, before any operational consumer.

``verify_diagnostic_bytes`` (D89-C) now also takes ``max_required`` (an
injected bound, no default, not an approved threshold) and REJECTS, as an
incomplete ``DiagnosticVerdict`` whose one problem starts with
``rejected:`` and before any parsing or iteration of the population:

- ``approved_empty`` that is not an actual ``bool``;
- ``record_id``, ``scope`` or ``run_id`` that is not a ``str``;
- ``required`` that is not ``None``, a ``list`` or a ``tuple`` (a
  generator, set, dict, string or any other iterable: no arbitrary
  iteration), or that holds more than ``max_required`` observations;
- an element that is not exactly a ``RequiredObservation``, or whose
  identity fields have the wrong types (``kind``/``target`` str,
  ``episode``/``site`` str or None, ``count`` int, ``fields`` a tuple of
  str). A wrong VALUE (a count below one, ambiguous identities) stays a
  verdict problem, as before.

The shared verdict (``_judge``) no longer builds ``list(range(begin.n,
seal.submitted + 1))`` from authenticated fields: the continuity of the row
numbers is checked by length and order, without allocating the range. Its
results on valid and invalid inputs are compared with the FROZEN D89
``verify_diagnostic`` (``support.frozen_d89``), not with the changed code.
The legacy path API keeps its behavior for invalid typed inputs.
"""

from __future__ import annotations

import importlib
import json
import os
import tracemalloc
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import diagnostic as dg
from agent_core_supervisor.diagnostic import (
    DiagnosticVerdict,
    RequiredObservation,
    diag_head_path,
    diag_path,
    verify_diagnostic,
)
from support import frozen_d89

_d89c: Any = importlib.import_module("test_d89_c_diagnostic_bytes")
KEY: bytes = _d89c.KEY
RECORD_ID: str = _d89c.RECORD_ID
LIMITS: dict[str, int] = _d89c.LIMITS
REQ: list[RequiredObservation] = _d89c.REQ
QUERIES: list[Any] = _d89c.QUERIES
MUTATIONS: dict[str, Any] = _d89c.MUTATIONS
_write: Callable[[Path], Path] = _d89c._write
_store: Callable[..., None] = _d89c._store
FROZEN: Any = frozen_d89.load("diagnostic")


def _bytes(
    data: bytes,
    head: bytes | None,
    *,
    required: Any = None,
    approved_empty: Any = False,
    run_id: Any = "",
    record_id: Any = RECORD_ID,
    scope: Any = "s1",
    **limits: Any,
) -> DiagnosticVerdict:
    verify: Callable[..., DiagnosticVerdict] = dg.verify_diagnostic_bytes
    return verify(
        data,
        head,
        KEY,
        record_id,
        scope,
        **{**LIMITS, **limits},
        required=required,
        approved_empty=approved_empty,
        run_id=run_id,
    )


def _files(path: Path) -> tuple[bytes, bytes]:
    return diag_path(path).read_bytes(), diag_head_path(path).read_bytes()


def _legacy(path: Path, scope: str, **kwargs: Any) -> tuple[tuple[Any, ...], ...]:
    """The path API, frozen D89 and current, as comparable tuples."""
    out = []
    record_id = kwargs.pop("record_id", RECORD_ID)
    for verify in (FROZEN.verify_diagnostic, verify_diagnostic):
        v = verify(path, KEY, record_id, scope, **kwargs)
        out.append((v.complete, v.problems, v.rows))
    return tuple(out)


def _resign(path: Path, change: Callable[[list[dict[str, Any]]], None]) -> None:
    """Rewrite the diagnostic's rows with ``change`` and sign the result
    (lines, chain and head) with the test key -- authenticated input."""
    lines = [json.loads(raw) for raw in diag_path(path).read_bytes().split(b"\n")[:-1]]
    rows = [line["row"] for line in lines]
    change(rows)
    out, prev = [], "0" * 64
    for n, row in enumerate(rows):
        line: dict[str, Any] = {"seq": n, "prev": prev, "row": row}
        line["mac"] = dg._line_mac(KEY, line)
        raw = json.dumps(line, sort_keys=True).encode()
        out.append(raw + b"\n")
        prev = dg._hash(raw)
    head = {"record_id": RECORD_ID, "seq": len(rows) - 1, "hash": prev}
    head["mac"] = dg._mac(KEY, dg._HEAD_DOMAIN, head)
    _store(path, b"".join(out), json.dumps(head).encode())


def _row(rows: list[dict[str, Any]], kind: str, scope: str = "s1") -> dict[str, Any]:
    return next(r for r in rows if r.get("kind") == kind and r.get("scope") == scope)


def test_d91_c_the_effective_uid_is_recorded() -> None:
    print(f"\nD91-C euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize("value", [1, 0, "yes", None, 1.0])
def test_d91_c_approved_empty_must_be_a_bool(tmp_path: Path, value: Any) -> None:
    data, head = _files(_write(tmp_path))
    verdict = _bytes(data, head, scope="empty", required=[], approved_empty=value)
    assert verdict == DiagnosticVerdict(False, ("rejected: approved_empty must be a bool",), ())


def test_d91_c_valid_approved_empty_semantics_are_kept(tmp_path: Path) -> None:
    path = _write(tmp_path)
    data, head = _files(path)
    empties: tuple[Any, ...] = ([], ())
    for required in empties:
        assert _bytes(data, head, scope="empty", required=required, approved_empty=True).complete
        refused = _bytes(data, head, scope="empty", required=required, approved_empty=False)
        assert refused.problems == ("an empty inventory that is not approved to be empty",)


def _generator() -> Iterator[RequiredObservation]:
    yield from REQ


@pytest.mark.parametrize(
    "required",
    [
        pytest.param(lambda: _generator(), id="generator"),
        pytest.param(lambda: iter(REQ), id="iterator"),
        pytest.param(lambda: set(REQ), id="set"),
        pytest.param(lambda: frozenset(REQ), id="frozenset"),
        pytest.param(lambda: {r: 1 for r in REQ}, id="dict"),
        pytest.param(lambda: "removal", id="str"),
        pytest.param(lambda: REQ[0], id="a-bare-observation"),
        pytest.param(lambda: range(3), id="range"),
    ],
)
def test_d91_c_required_must_be_a_concrete_finite_sequence(
    tmp_path: Path, required: Callable[[], Any]
) -> None:
    data, head = _files(_write(tmp_path))
    value = required()
    verdict = _bytes(data, head, required=value)
    assert verdict == DiagnosticVerdict(
        False, ("rejected: required must be None, a list or a tuple",), ()
    )
    if hasattr(value, "__next__"):  # not iterated: nothing was consumed
        assert next(value) == REQ[0]


def test_d91_c_the_population_bound_is_checked_before_its_elements(tmp_path: Path) -> None:
    data, head = _files(_write(tmp_path))
    too_many = [object()] * 3  # invalid elements: the count is checked first
    assert _bytes(data, head, required=too_many, max_required=2) == DiagnosticVerdict(
        False, ("rejected: the required inventory exceeds 2 observations",), ()
    )
    assert _bytes(data, head, required=REQ, max_required=1).complete  # exactly at the bound
    for bad in (0, -1, True, 1.5, None):
        assert _bytes(data, head, required=REQ, max_required=bad) == DiagnosticVerdict(
            False, ("rejected: max_required must be a positive int",), ()
        )


class Sub(RequiredObservation):
    pass


def _obs(**change: Any) -> RequiredObservation:
    item = RequiredObservation("removal", "r-0", None)
    for name, value in change.items():
        object.__setattr__(item, name, value)
    return item


@pytest.mark.parametrize(
    ("element", "problem"),
    [
        (("removal", "r-0", None), "required[0] must be a RequiredObservation"),
        (Sub("removal", "r-0", None), "required[0] must be a RequiredObservation"),
        (_obs(kind=1), "required[0].kind must be a str"),
        (_obs(target=None), "required[0].target must be a str"),
        (_obs(episode=7), "required[0].episode must be a str or None"),
        (_obs(site=b"x"), "required[0].site must be a str or None"),
        (_obs(count=True), "required[0].count must be an int"),
        (_obs(count="1"), "required[0].count must be an int"),
        (_obs(count=1.0), "required[0].count must be an int"),
        (_obs(fields=["result"]), "required[0].fields must be a tuple of str"),
        (_obs(fields=("result", 1)), "required[0].fields must be a tuple of str"),
    ],
)
def test_d91_c_required_elements_and_identities_are_typed(
    tmp_path: Path, element: Any, problem: str
) -> None:
    data, head = _files(_write(tmp_path))
    verdict = _bytes(data, head, required=[element])
    assert verdict == DiagnosticVerdict(False, (f"rejected: {problem}",), ())


@pytest.mark.parametrize(
    ("name", "value"),
    [("record_id", None), ("record_id", 1), ("scope", b"s1"), ("run_id", None)],
)
def test_d91_c_identities_of_the_query_are_str(tmp_path: Path, name: str, value: Any) -> None:
    data, head = _files(_write(tmp_path))
    verdict = _bytes(data, head, required=REQ, **{name: value})
    assert verdict == DiagnosticVerdict(False, (f"rejected: {name} must be a str",), ())


def test_d91_c_wrong_values_stay_verdict_problems(tmp_path: Path) -> None:
    """A count below one and ambiguous identities are not type errors:
    they remain the problems D64-05 defined, through both interfaces."""
    path = _write(tmp_path)
    data, head = _files(path)
    for required in (
        [RequiredObservation("removal", "r-0", None, count=0)],
        [RequiredObservation("removal", "r-0", None), RequiredObservation("removal", "r-0", None)],
    ):
        new = _bytes(data, head, required=required)
        old = verify_diagnostic(path, KEY, RECORD_ID, "s1", required=required)
        assert new == old
        assert not new.complete
        assert not new.problems[0].startswith("rejected:")


def test_d91_c_the_snapshot_of_required_is_used(tmp_path: Path) -> None:
    """The population is copied once it is validated: the verdict is about
    the validated items."""
    path = _write(tmp_path)
    data, head = _files(path)
    required = list(REQ)
    assert _bytes(data, head, required=required) == verify_diagnostic(
        path, KEY, RECORD_ID, "s1", required=REQ
    )


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_d91_c_the_path_api_equals_frozen_d89(tmp_path: Path, name: str) -> None:
    """Every D89-C case and query: the current ``verify_diagnostic`` gives
    the verdict the FROZEN D89 module gives."""
    path = _write(tmp_path)
    mutate, _ = MUTATIONS[name]
    data, head = mutate(*_files(path))
    _store(path, data, head)
    for scope, required, approved_empty, run_id, record_id in QUERIES:
        frozen, now = _legacy(
            path,
            scope,
            required=required,
            approved_empty=approved_empty,
            run_id=run_id,
            record_id=record_id,
        )
        assert now == frozen


def test_d91_c_the_path_api_keeps_its_behavior_for_invalid_typed_inputs(
    tmp_path: Path,
) -> None:
    path = _write(tmp_path)
    cases: tuple[dict[str, Any], ...] = (
        {"required": _generator()},
        {"required": iter(REQ)},
        {"required": set(REQ)},
        {"required": REQ, "approved_empty": 1},
        {"required": [("removal", "r-0", None)]},
        {"required": [_obs(count="1")]},
        {"required": REQ, "run_id": None},
        {"required": REQ, "record_id": None},
    )
    for kwargs in cases:
        frozen_kwargs = dict(kwargs)
        if hasattr(kwargs["required"], "__next__"):
            frozen_kwargs["required"] = iter(REQ)  # a fresh one for each interface
        frozen = FROZEN.verify_diagnostic(
            path, KEY, frozen_kwargs.pop("record_id", RECORD_ID), "s1", **frozen_kwargs
        )
        now = verify_diagnostic(path, KEY, kwargs.pop("record_id", RECORD_ID), "s1", **kwargs)
        assert (now.complete, now.problems, now.rows) == (
            frozen.complete,
            frozen.problems,
            frozen.rows,
        ), kwargs


CONTINUITY: dict[str, Callable[[list[dict[str, Any]]], None]] = {
    "a-row-missing": lambda rows: rows.remove(_row_n(rows, 2)),
    "a-row-repeated": lambda rows: rows.insert(rows.index(_row_n(rows, 2)), _row_n(rows, 2)),
    "seal-before-begin-number": lambda rows: _row(rows, "seal").update(submitted=0),
    "float-numbers": lambda rows: _row_n(rows, 2).update(n=2.0),
    "bool-begin": lambda rows: _row(rows, "begin").update(n=True),
    "mixed-number-types": lambda rows: _row_n(rows, 2).update(n="2"),
    "large-span-1e5": lambda rows: _row(rows, "seal").update(submitted=100_000),
    "negative-span": lambda rows: _row(rows, "seal").update(submitted=-5),
}


def _row_n(rows: list[dict[str, Any]], n: int) -> dict[str, Any]:
    return next(r for r in rows if r.get("n") == n)


@pytest.mark.parametrize("name", list(CONTINUITY))
def test_d91_c_the_bounded_continuity_check_equals_frozen_d89(tmp_path: Path, name: str) -> None:
    path = _write(tmp_path)
    _resign(path, CONTINUITY[name])
    frozen, now = _legacy(path, "s1", required=REQ)
    assert now == frozen
    # frozen D89 compares numbers with ``==``: 2.0 and True count as 2 and 1,
    # so those collections stay complete (a legacy permissiveness, kept and
    # documented); every other case here is incomplete in both
    assert now[0] is (name in ("float-numbers", "bool-begin"))
    data, head = _files(path)
    assert _bytes(data, head, required=REQ) == verify_diagnostic(
        path, KEY, RECORD_ID, "s1", required=REQ
    )


def test_d91_c_an_authenticated_huge_span_allocates_no_range(tmp_path: Path) -> None:
    """``seal.submitted`` of 10**15 (authenticated): frozen D89 would build a
    10**15-element list (not run here). Now: the same problem, small memory."""
    path = _write(tmp_path)
    _resign(path, lambda rows: _row(rows, "seal").update(submitted=10**15))
    data, head = _files(path)
    tracemalloc.start()
    try:
        verdict = _bytes(data, head, required=REQ)
        legacy = verify_diagnostic(path, KEY, RECORD_ID, "s1", required=REQ)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert verdict == legacy
    assert "rows are missing or repeated between the begin and the seal" in verdict.problems
    assert peak < 4 << 20, peak  # far below one list of 10**15 entries
