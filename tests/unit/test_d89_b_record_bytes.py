"""D89-B (C1, OD-87-6): pure byte verification of a supervisor record.

``SupervisorRecord.verify_bytes(data, head_raw, key, *, max_record_bytes,
max_head_bytes, max_lines)`` verifies a record and its head that the caller
ALREADY holds as bytes (for example, a verified snapshot). It opens no
path, takes no lock, writes or repairs nothing and holds no operational
authority. It runs the same validation as ``inspect`` (``_load``: structure,
chain, MACs, genesis, head MAC, record id, head correspondence, the
one-line-behind head and the partial last line) and returns the same
``(record_id, events, partial)``.

Contracts checked here:

- old versus new: for every case, ``verify_bytes`` of the bytes ``inspect``
  reads gives the same result, or the same exception type and message;
- the one deliberate difference: a parser resource failure (JSON nesting
  beyond the parser's recursion bound) is ``SupervisorRecordError`` here,
  while ``inspect`` keeps raising ``RecursionError`` (unchanged);
- the input bounds are injected (no default is an approved production
  threshold) and checked BEFORE any parsing:
  ``SupervisorRecordLimitError``, a ``SupervisorRecordError``;
- arguments of the wrong type or limit are ``TypeError``/``ValueError``;
- no filesystem access: the helpers that open, lock, read or sync fail the
  test if called.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from agent_core_supervisor.record import SupervisorRecord, head_path

KEY = b"d89-record-key-0123456789abcdef!"
LIMITS: dict[str, int] = {  # unapproved synthetic values (no production threshold)
    "max_record_bytes": 1 << 20,
    "max_head_bytes": 4096,
    "max_lines": 1000,
}


def _lines(data: bytes) -> list[dict[str, Any]]:
    return [json.loads(raw) for raw in data.splitlines()]


def _dump(lines: list[dict[str, Any]]) -> bytes:
    return b"".join(json.dumps(line, sort_keys=True).encode() + b"\n" for line in lines)


def _mac(line: dict[str, Any], key: bytes = KEY) -> str:
    return SupervisorRecord(Path(), key, -1, -1, [])._mac(line)


def _sign(line: dict[str, Any]) -> dict[str, Any]:
    line = {k: line[k] for k in ("seq", "prev", "event")}
    line["mac"] = _mac(line)
    return line


def _head(record_id: str, seq: int, digest: str, key: bytes = KEY) -> bytes:
    doc: dict[str, Any] = {"record_id": record_id, "seq": seq, "hash": digest}
    body = json.dumps(doc, sort_keys=True).encode()
    doc["mac"] = hmac.new(key, b"agent-core/deadline-supervisor-head/v2\x00" + body, "sha256")
    doc["mac"] = doc["mac"].hexdigest()
    return json.dumps(doc, sort_keys=True).encode()


def _hash(line: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(line, sort_keys=True).encode()).hexdigest()


def _record(tmp_path: Path, events: int = 2, name: str = "ds.log") -> tuple[Path, list[bytes]]:
    """A genuine record with ``events`` events; the head bytes after each line."""
    path = tmp_path / name
    record = SupervisorRecord.create(path, KEY)
    heads = [head_path(path).read_bytes()]
    try:
        for n in range(events):
            record.append({"kind": "event", "n": n})
            heads.append(head_path(path).read_bytes())
    finally:
        record.close()
    return path, heads


Case = Callable[[bytes, list[bytes], bytes], tuple[bytes, bytes]]


def _relink(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    prev = "0" * 64
    for n, line in enumerate(lines):
        signed = _sign({"seq": n, "prev": prev, "event": line["event"]})
        out.append(signed)
        prev = _hash(signed)
    return out


def _bad_mac(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    lines = _lines(data)
    lines[1]["mac"] = "0" * 64
    return _dump(lines), heads[-1]


def _changed_event(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    lines = _lines(data)
    lines[1]["event"]["n"] = 99
    return _dump(lines), heads[-1]


def _swapped(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    lines = _lines(data)
    lines[1], lines[2] = lines[2], lines[1]
    return _dump(lines), heads[-1]


def _no_genesis(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    lines = _relink(_lines(data)[1:])  # genuine MACs, but line 0 is an event
    return _dump(lines), _head("x" * 32, len(lines) - 1, _hash(lines[-1]))


def _missing_end(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    return _dump(_lines(data)[:2]), heads[-1]


def _names_other(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    head = json.loads(heads[-1])
    return data, _head(head["record_id"], head["seq"], "f" * 64)


def _forged_head(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    head = json.loads(heads[-1])
    head["mac"] = "0" * 64
    return data, json.dumps(head, sort_keys=True).encode()


def _wrong_key_head(data: bytes, heads: list[bytes], other: bytes) -> tuple[bytes, bytes]:
    head = json.loads(heads[-1])
    return data, _head(head["record_id"], head["seq"], head["hash"], key=b"z" * 32)


CASES: dict[str, Case] = {
    "valid": lambda d, h, o: (d, h[-1]),
    "partial-last-line": lambda d, h, o: (d + b'{"seq": 3, "pr', h[-1]),
    "head-one-behind": lambda d, h, o: (d, h[-2]),
    "head-two-behind": lambda d, h, o: (d, h[0]),
    "empty-record": lambda d, h, o: (b"", h[-1]),
    "only-a-partial-line": lambda d, h, o: (b'{"seq": 0', h[-1]),
    "malformed-line": lambda d, h, o: (d.replace(d.splitlines()[1], b"not json"), h[-1]),
    "line-not-an-object": lambda d, h, o: (d.replace(d.splitlines()[1], b"[1, 2]"), h[-1]),
    "invalid-mac": _bad_mac,
    "changed-event": _changed_event,
    "broken-chain": _swapped,
    "first-line-not-genesis": _no_genesis,
    "complete-lines-missing": _missing_end,
    "head-names-another-line": _names_other,
    "head-forged": _forged_head,
    "head-other-key": _wrong_key_head,
    "head-of-another-record": lambda d, h, o: (d, o),
    "head-empty": lambda d, h, o: (d, b""),
    "head-not-json": lambda d, h, o: (d, b"not json"),
    "head-not-an-object": lambda d, h, o: (d, b"[]"),
    "head-without-mac": lambda d, h, o: (d, b'{"record_id": "x", "seq": 0, "hash": "0"}'),
}


def _outcome(call: Callable[[], Any]) -> tuple[str, Any]:
    try:
        return "ok", call()
    except Exception as exc:  # noqa: BLE001 -- compared, never swallowed
        return type(exc).__name__, str(exc)


def test_d89_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD89-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize("case", sorted(CASES))
def test_d89_b_verify_bytes_matches_inspect(tmp_path: Path, case: str) -> None:
    """Old versus new on the same bytes: same result, or the same
    exception type and message."""
    path, heads = _record(tmp_path)
    _, other_heads = _record(tmp_path / "other")
    data, head = CASES[case](path.read_bytes(), heads, other_heads[-1])
    path.write_bytes(data)
    head_path(path).write_bytes(head)
    old = _outcome(lambda: SupervisorRecord.inspect(path, KEY))
    locked = _outcome(lambda: SupervisorRecord.inspect_locked(path, KEY))
    new = _outcome(lambda: SupervisorRecord.verify_bytes(data, head, KEY, **LIMITS))
    assert new == old == locked
    if case in ("valid", "partial-last-line", "head-one-behind"):
        assert new[0] == "ok"
        record_id, events, partial = new[1]
        assert events == [{"kind": "event", "n": 0}, {"kind": "event", "n": 1}]
        assert partial is (case == "partial-last-line")
        assert record_id == json.loads(heads[0])["record_id"]
    else:
        assert new[0] == "SupervisorRecordError", new


def test_d89_b_the_path_apis_are_unchanged_for_missing_and_locked_files(tmp_path: Path) -> None:
    """Acquisition stays in the path APIs: a missing head or a held lock is
    reported by them exactly as before (``verify_bytes`` has no files)."""
    path, _ = _record(tmp_path)
    held = sr.acquire_lock(path)
    try:
        with pytest.raises(sr.SupervisorRecordBusyError, match="another supervisor"):
            SupervisorRecord.inspect(path, KEY)
        assert SupervisorRecord.inspect_locked(path, KEY)[1][0] == {"kind": "event", "n": 0}
    finally:
        os.close(held)
    head_path(path).unlink()
    for call in (SupervisorRecord.inspect, SupervisorRecord.inspect_locked):
        with pytest.raises(sr.SupervisorRecordError, match="the head is missing"):
            call(path, KEY)


def test_d89_b_a_parser_resource_failure_is_a_record_error(tmp_path: Path) -> None:
    """The one deliberate difference, for the new interface only: JSON
    nesting beyond the parser's recursion bound is rejected as a record
    error; ``inspect`` keeps its behavior (``RecursionError``)."""
    path, heads = _record(tmp_path)
    data = path.read_bytes()
    deep = data.replace(data.splitlines()[1], b"[" * 100_000 + b"]" * 100_000)
    path.write_bytes(deep)
    with pytest.raises(RecursionError):
        SupervisorRecord.inspect(path, KEY)
    with pytest.raises(sr.SupervisorRecordError, match="line nesting"):
        SupervisorRecord.verify_bytes(
            deep, heads[-1], KEY, **dict(LIMITS, max_record_bytes=1 << 21)
        )


@pytest.mark.parametrize(
    ("limit", "value", "message"),
    [
        ("max_record_bytes", 10, "the record exceeds 10 bytes"),
        ("max_head_bytes", 10, "the head exceeds 10 bytes"),
        ("max_lines", 2, "the record exceeds 2 lines"),
    ],
)
def test_d89_b_the_injected_bounds_are_checked_before_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, value: int, message: str
) -> None:
    path, heads = _record(tmp_path)
    data = path.read_bytes()

    def parse(*_: Any) -> None:
        raise AssertionError("parsed before the bounds were checked")

    monkeypatch.setattr(SupervisorRecord, "_load", parse)
    with pytest.raises(sr.SupervisorRecordLimitError, match=message):
        SupervisorRecord.verify_bytes(data, heads[-1], KEY, **dict(LIMITS, **{limit: value}))
    assert issubclass(sr.SupervisorRecordLimitError, sr.SupervisorRecordError)


def test_d89_b_inputs_exactly_at_the_bounds_are_verified(tmp_path: Path) -> None:
    path, heads = _record(tmp_path)
    data, head = path.read_bytes(), heads[-1]
    exact = {"max_record_bytes": len(data), "max_head_bytes": len(head), "max_lines": 3}
    assert SupervisorRecord.verify_bytes(data, head, KEY, **exact)[2] is False


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"data": "text"}, TypeError),
        ({"data": bytearray(b"x")}, TypeError),
        ({"head_raw": "text"}, TypeError),
        ({"key": "text-key-0123456789"}, TypeError),
        ({"key": b"short"}, ValueError),
        ({"max_record_bytes": 0}, ValueError),
        ({"max_head_bytes": -1}, ValueError),
        ({"max_lines": True}, TypeError),
        ({"max_lines": 1.5}, TypeError),
    ],
)
def test_d89_b_invalid_arguments_are_refused(
    tmp_path: Path, kwargs: dict[str, Any], error: type[Exception]
) -> None:
    path, heads = _record(tmp_path)
    args: dict[str, Any] = {"data": path.read_bytes(), "head_raw": heads[-1], "key": KEY}
    args.update(LIMITS)
    args.update(kwargs)
    with pytest.raises(error):
        SupervisorRecord.verify_bytes(**args)


def test_d89_b_verify_bytes_touches_no_file_lock_or_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, heads = _record(tmp_path)
    data = path.read_bytes()

    def forbidden(*_: Any, **__: Any) -> Any:
        raise AssertionError("verify_bytes touched the filesystem")

    class Forbidden:
        """Stands for the record module's ``os``/``fcntl``: any use fails."""

        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"verify_bytes used {name}")

    # only the record module's own references are replaced (not the modules)
    for name in ("_read", "_lock", "_sync_dir", "_check_file", "head_path", "lock_path"):
        monkeypatch.setattr(sr, name, forbidden)
    monkeypatch.setattr(sr, "os", Forbidden())
    monkeypatch.setattr(sr, "fcntl", Forbidden())
    try:
        _, events, partial = SupervisorRecord.verify_bytes(data, heads[-1], KEY, **LIMITS)
    finally:
        monkeypatch.undo()
    assert (len(events), partial) == (2, False)
    assert path.read_bytes() == data  # and nothing was changed


def test_d89_b_verify_bytes_never_repairs_a_partial_last_line(tmp_path: Path) -> None:
    path, heads = _record(tmp_path)
    data = path.read_bytes() + b'{"seq": 3'
    first = SupervisorRecord.verify_bytes(data, heads[-1], KEY, **LIMITS)
    second = SupervisorRecord.verify_bytes(data, heads[-1], KEY, **LIMITS)
    assert first == second
    assert first[2] is True
