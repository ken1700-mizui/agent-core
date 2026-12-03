"""D89-C (C4, OD-87-6): pure byte verification of a diagnostic record.

``verify_diagnostic_bytes(data, head_raw, key, record_id, scope, *,
max_diagnostic_bytes, max_head_bytes, max_lines, required=None,
approved_empty=False, run_id="")`` verifies a diagnostic file and its head
that the caller ALREADY holds as bytes (``head_raw`` is ``None`` when the
caller holds no head). Acquisition is separated from validation: it opens
no path, takes no lock, writes or repairs nothing and holds no authority.
It runs the same validation as ``verify_diagnostic`` (line structure, chain,
MACs, genesis, the head's structure and MAC, record identity, scope, run
and inventory binding, required observations and coverage, approved-empty
semantics, the head naming the last line, the cut last line) and returns
the same ``DiagnosticVerdict``; like ``verify_diagnostic`` it never raises.

Contracts checked here:

- old versus new: for every case and every query, ``verify_diagnostic_bytes``
  of the bytes ``verify_diagnostic`` reads gives an EQUAL verdict;
- the input bounds are injected (no default is an approved production
  threshold) and checked BEFORE any parsing; a rejected or invalid input is
  an incomplete verdict whose only problem starts with ``rejected:``;
- no filesystem access: the module's ``os`` and its reader fail the test if
  used;
- the path API ``verify_diagnostic`` and the writer's reopen are unchanged.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import diagnostic as dg
from agent_core_supervisor.diagnostic import (
    DiagnosticVerdict,
    DiagnosticWriter,
    RequiredObservation,
    diag_head_path,
    diag_path,
    verify_diagnostic,
)

KEY = b"d89-diagnostic-key-0123456789ab!"
OTHER_KEY = b"d89-another-diagnostic-key-0123!"
RECORD_ID = "d89-record-0001"
# synthetic test values only -- NOT approved production thresholds
LIMITS: dict[str, int] = {
    "max_diagnostic_bytes": 1 << 20,
    "max_head_bytes": 4096,
    "max_lines": 1000,
    "max_required": 64,  # D91-C: the required-population bound of the new API
}
REQ = [RequiredObservation("removal", "r-0", None)]

# (scope, required, approved_empty, run_id, record_id)
Query = tuple[str, list[RequiredObservation] | None, bool, str, str]
QUERIES: list[Query] = [
    ("s1", REQ, False, "", RECORD_ID),  # complete
    ("s1", REQ, False, "", "another-record"),  # record identity
    ("s1", REQ, False, "run-2", RECORD_ID),  # run binding
    ("s1", [RequiredObservation("removal", "r-2", None)], False, "", RECORD_ID),
    ("s1", None, False, "", RECORD_ID),  # no inventory
    ("empty", [], True, "", RECORD_ID),  # approved empty: complete
    ("empty", [], False, "", RECORD_ID),  # empty, not approved
    ("loose", [], True, "", RECORD_ID),  # begun without an inventory
    ("extra", [], True, "", RECORD_ID),  # an observation outside the inventory
    ("never-begun", REQ, False, "", RECORD_ID),
]


def _write(tmp_path: Path) -> Path:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    path.parent.mkdir(mode=0o700)
    w = DiagnosticWriter(path, KEY, RECORD_ID, start_thread=False)
    assert w.failed is None
    w.begin("s1", required=REQ)
    w.submit("removal", site="test", target="r-0", result="removed_by_ds", start_ns=1, return_ns=2)
    w.seal("s1")
    w.begin("empty", required=[])
    w.seal("empty")
    w.begin("loose")
    w.seal("loose")
    w.begin("extra", required=[])
    w.submit("removal", site="test", target="r-9", result="removed_by_ds", start_ns=3, return_ns=4)
    w.seal("extra")
    assert w.run_pending()
    assert w.close()
    assert w.failed is None
    return path


def _lines(data: bytes) -> list[bytes]:
    return data.split(b"\n")[:-1]


def _join(lines: list[bytes]) -> bytes:
    return b"".join(line + b"\n" for line in lines)


def _relined(data: bytes, n: int, change: Callable[[dict[str, Any]], None]) -> bytes:
    lines = _lines(data)
    doc = json.loads(lines[n])
    change(doc)
    lines[n] = json.dumps(doc, sort_keys=True).encode()
    return _join(lines)


def _head(doc: dict[str, Any], key: bytes = KEY) -> bytes:
    body = {k: v for k, v in doc.items() if k != "mac"}
    return json.dumps({**body, "mac": dg._mac(key, dg._HEAD_DOMAIN, body)}).encode()


def _set_row(doc: dict[str, Any]) -> None:
    doc["row"]["target"] = "r-changed"


def _set_mac(doc: dict[str, Any]) -> None:
    doc["mac"] = "é" * 64  # a non-ASCII MAC: compare_digest raises TypeError


Mutation = Callable[[bytes, bytes], tuple[bytes, bytes | None]]
MUTATIONS: dict[str, tuple[Mutation, str]] = {
    "valid": (lambda d, h: (d, h), ""),
    "cut-last-line": (lambda d, h: (d + b'{"seq": 99, "prev"', h), "a cut line follows"),
    "line-does-not-parse": (
        lambda d, h: (_join([*_lines(d)[:2], b"not json", *_lines(d)[3:]]), h),
        "unreadable: diagnostic line 2 does not parse",
    ),
    "line-malformed": (
        lambda d, h: (_join([*_lines(d)[:2], b'{"seq": 2}', *_lines(d)[3:]]), h),
        "unreadable: diagnostic line 2 is malformed",
    ),
    "line-not-an-object": (
        lambda d, h: (_join([*_lines(d)[:2], b"[1, 2]", *_lines(d)[3:]]), h),
        "unreadable: diagnostic line 2 is malformed",
    ),
    "line-mac-invalid": (
        lambda d, h: (_relined(d, 2, _set_row), h),
        "unreadable: diagnostic line 2 fails its MAC",
    ),
    "line-mac-not-ascii": (
        lambda d, h: (_relined(d, 2, _set_mac), h),
        "unreadable: TypeError",
    ),
    "chain-broken": (
        lambda d, h: (_join([*_lines(d)[:2], *_lines(d)[3:]]), h),
        "unreadable: diagnostic line 2 breaks the chain",
    ),
    "no-genesis": (lambda d, h: (b"", h), "unreadable: the diagnostic file has no genesis"),
    "suffix-missing": (
        lambda d, h: (_join(_lines(d)[:-1]), h),
        "the head does not name the last line",
    ),
    "head-missing": (lambda d, h: (d, None), "no valid head"),
    "head-empty": (lambda d, h: (d, b""), "no valid head"),
    "head-not-json": (lambda d, h: (d, b"{"), "no valid head"),
    "head-not-utf8": (lambda d, h: (d, b"\xff\xfe"), "no valid head"),
    "head-not-an-object": (lambda d, h: (d, b"[1, 2, 3]"), "no valid head"),
    "head-keys-wrong": (
        lambda d, h: (d, json.dumps({**json.loads(h), "extra": 1}).encode()),
        "no valid head",
    ),
    "head-forged": (
        lambda d, h: (d, json.dumps({**json.loads(h), "seq": 1}).encode()),
        "no valid head",
    ),
    "head-other-key": (lambda d, h: (d, _head(json.loads(h), OTHER_KEY)), "no valid head"),
    "head-another-record": (
        lambda d, h: (d, _head({**json.loads(h), "record_id": "another-record"})),
        "the head belongs to another record",
    ),
    "head-names-an-earlier-line": (
        lambda d, h: (d, _head({**json.loads(h), "seq": 1})),
        "the head does not name the last line",
    ),
}


def _old(path: Path, q: Query) -> DiagnosticVerdict:
    scope, required, approved_empty, run_id, record_id = q
    return verify_diagnostic(
        path, KEY, record_id, scope, required=required, approved_empty=approved_empty, run_id=run_id
    )


def _new(data: Any, head: Any, q: Query, **limits: Any) -> DiagnosticVerdict:
    scope, required, approved_empty, run_id, record_id = q
    verify: Callable[..., DiagnosticVerdict] = dg.verify_diagnostic_bytes
    return verify(
        data,
        head,
        KEY,
        record_id,
        scope,
        **(limits or LIMITS),
        required=required,
        approved_empty=approved_empty,
        run_id=run_id,
    )


def _store(path: Path, data: bytes, head: bytes | None) -> None:
    diag_path(path).write_bytes(data)
    if head is None:
        diag_head_path(path).unlink()
    else:
        diag_head_path(path).write_bytes(head)
    assert diag_path(path).stat().st_mode & 0o077 == 0


def test_d89_c_the_effective_uid_is_recorded() -> None:
    print(f"\nD89-C euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_d89_c_old_and_new_verdicts_are_equal(tmp_path: Path, name: str) -> None:
    path = _write(tmp_path)
    mutate, expected = MUTATIONS[name]
    data, head = mutate(diag_path(path).read_bytes(), diag_head_path(path).read_bytes())
    _store(path, data, head)
    old = [_old(path, q) for q in QUERIES]
    # the old verdicts are what the case is meant to exercise (not vacuous)
    first = old[0]
    if expected:
        assert not first.complete
        assert any(p.startswith(expected) or expected in p for p in first.problems), first
    else:
        assert first.complete, first
    assert [_new(data, head, q) for q in QUERIES] == old
    assert (diag_path(path).read_bytes(), diag_path(path).exists()) == (data, True)


def test_d89_c_the_queries_cover_the_verdict_contract(tmp_path: Path) -> None:
    """The valid case: what each query exercises, through both interfaces."""
    path = _write(tmp_path)
    data, head = diag_path(path).read_bytes(), diag_head_path(path).read_bytes()
    seen = []
    for q in QUERIES:
        old, new = _old(path, q), _new(data, head, q)
        assert new == old
        seen.append((new.complete, new.problems[0] if new.problems else ""))
    assert seen == [
        (True, ""),
        (False, "bound to another main record"),
        (False, "the collection was not bound to this required inventory"),
        (False, "the collection was not bound to this required inventory"),
        (False, "no required inventory: completeness cannot be shown"),
        (True, ""),
        (False, "an empty inventory that is not approved to be empty"),
        (False, "the collection was not bound to this required inventory"),
        (False, "1 observation(s) outside the approved inventory"),
        (False, "no single begin of the scope"),
    ]


def test_d89_c_a_parser_resource_failure_is_the_same_incomplete_verdict(tmp_path: Path) -> None:
    """JSON nesting beyond the parser's recursion bound: both interfaces give
    the same incomplete verdict (neither raises; no behavior change)."""
    path = _write(tmp_path)
    lines = _lines(diag_path(path).read_bytes())
    lines[2] = b"[" * 100_000 + b"]" * 100_000
    data, head = _join(lines), diag_head_path(path).read_bytes()
    _store(path, data, head)
    q = QUERIES[0]
    old = _old(path, q)
    assert not old.complete
    assert old.problems[0].startswith("unreadable: RecursionError")
    assert _new(data, head, q, **dict(LIMITS, max_diagnostic_bytes=1 << 21)) == old


@pytest.mark.parametrize(
    ("limit", "value", "problem"),
    [
        ("max_diagnostic_bytes", 10, "rejected: the diagnostic exceeds 10 bytes"),
        ("max_head_bytes", 10, "rejected: the head exceeds 10 bytes"),
        ("max_lines", 3, "rejected: the diagnostic exceeds 3 lines"),
    ],
)
def test_d89_c_bounds_are_checked_before_any_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, value: int, problem: str
) -> None:
    path = _write(tmp_path)
    data, head = diag_path(path).read_bytes(), diag_head_path(path).read_bytes()

    class Forbidden:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"parsed before the bounds were checked: json.{name}")

    monkeypatch.setattr(dg, "json", Forbidden())
    verdict = _new(data, head, QUERIES[0], **dict(LIMITS, **{limit: value}))
    monkeypatch.undo()
    assert verdict == DiagnosticVerdict(False, (problem,), ())


def test_d89_c_inputs_exactly_at_the_bounds_are_verified(tmp_path: Path) -> None:
    path = _write(tmp_path)
    data, head = diag_path(path).read_bytes(), diag_head_path(path).read_bytes()
    exact = {
        "max_diagnostic_bytes": len(data),
        "max_head_bytes": len(head),
        "max_lines": data.count(b"\n"),
        "max_required": len(REQ),  # D91-C: exactly at the population bound too
    }
    assert _new(data, head, QUERIES[0], **exact) == _old(path, QUERIES[0])
    assert _new(data, head, QUERIES[0], **exact).complete
    cut = data + b'{"seq"'  # a cut last line is not counted as a line
    assert _new(cut, head, QUERIES[0], **dict(exact, max_diagnostic_bytes=len(cut))).problems[
        0
    ] == ("a cut line follows the last complete line")


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"data": "text"}, "rejected: data must be bytes"),
        ({"data": bytearray(b"x")}, "rejected: data must be bytes"),
        ({"head": "text"}, "rejected: head_raw must be bytes or None"),
        ({"key": "text"}, "rejected: key must be bytes"),
        ({"max_lines": 0}, "rejected: max_lines must be a positive int"),
        ({"max_lines": -1}, "rejected: max_lines must be a positive int"),
        ({"max_head_bytes": True}, "rejected: max_head_bytes must be a positive int"),
        ({"max_diagnostic_bytes": 1.5}, "rejected: max_diagnostic_bytes must be a positive int"),
    ],
)
def test_d89_c_invalid_arguments_are_rejected_without_raising(
    tmp_path: Path, change: dict[str, Any], problem: str
) -> None:
    path = _write(tmp_path)
    args: dict[str, Any] = {
        "data": diag_path(path).read_bytes(),
        "head": diag_head_path(path).read_bytes(),
        "key": KEY,
        **LIMITS,
    }
    args.update(change)
    scope, required, approved_empty, run_id, record_id = QUERIES[0]
    verify: Callable[..., DiagnosticVerdict] = dg.verify_diagnostic_bytes
    verdict = verify(
        args["data"],
        args["head"],
        args["key"],
        record_id,
        scope,
        max_diagnostic_bytes=args["max_diagnostic_bytes"],
        max_head_bytes=args["max_head_bytes"],
        max_lines=args["max_lines"],
        max_required=args["max_required"],  # D91-C: the new required bound
        required=required,
        approved_empty=approved_empty,
        run_id=run_id,
    )
    assert verdict == DiagnosticVerdict(False, (problem,), ())


def test_d89_c_verify_diagnostic_bytes_uses_no_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(tmp_path)
    data, head = diag_path(path).read_bytes(), diag_head_path(path).read_bytes()
    expected = [_old(path, q) for q in QUERIES]

    def forbidden(*_: Any, **__: Any) -> Any:
        raise AssertionError("verify_diagnostic_bytes used the filesystem")

    class Forbidden:
        """Stands for the diagnostic module's ``os``: any use fails."""

        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"verify_diagnostic_bytes used os.{name}")

    for name in ("_read", "_check", "_load", "diag_path", "diag_head_path"):
        monkeypatch.setattr(dg, name, forbidden)
    monkeypatch.setattr(dg, "os", Forbidden())
    try:
        got = [_new(data, head, q) for q in QUERIES]
    finally:
        monkeypatch.undo()
    assert got == expected
    assert (diag_path(path).read_bytes(), diag_head_path(path).read_bytes()) == (data, head)


def test_d89_c_the_path_api_and_the_writer_reopen_are_unchanged(tmp_path: Path) -> None:
    path = _write(tmp_path)
    missing = verify_diagnostic(tmp_path / "nowhere.log", KEY, RECORD_ID, "s1", required=REQ)
    assert not missing.complete
    assert missing.problems[0].startswith("unreadable: [Errno 2]")
    os.chmod(diag_head_path(path), 0o644)  # a head that is not private: no valid head
    assert "no valid head" in _old(path, QUERIES[0]).problems
    os.chmod(diag_head_path(path), 0o600)
    w = DiagnosticWriter(path, KEY, RECORD_ID, start_thread=False)  # continues a valid file
    assert w.failed is None
    w.begin("later", required=[])
    w.seal("later")
    assert w.run_pending()
    assert w.close()
    assert _old(path, ("later", [], True, "", RECORD_ID)).complete
    assert _old(path, QUERIES[0]).complete
