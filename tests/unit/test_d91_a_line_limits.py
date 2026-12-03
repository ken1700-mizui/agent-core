"""D91-A (D90-01, MEDIUM): C1's line limit counts the lines the parser parses.

D90: ``SupervisorRecord.verify_bytes`` checked ``max_lines`` against
``data.count(b"\\n")``, but the parser (``_load``, unchanged since D21) takes
the bytes up to the LAST LF and splits them with ``bytes.splitlines``,
which ends a line at LF, CR or CRLF. A genuine record whose genesis and two
events are separated by standalone CRs has ONE LF but THREE complete lines:
the preflight let it through ``max_lines=1`` and the parser then parsed all
three.

Now the preflight counts exactly what the parser will parse, without
copying or splitting the input: in ``data[:good_end]`` (``good_end`` = one
past the last LF, as in ``_load``), the LFs plus the CRs minus the CRLF
pairs. Bytes after the last LF are a partial tail; the parser never parses
them, and they are bounded by ``max_record_bytes`` only. Accepted record
formats, the path APIs and every validation step are unchanged.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from agent_core_supervisor.record import SupervisorRecord, head_path
from support import frozen_d89

KEY = b"d91-record-key-0123456789abcdef!"
LIMITS: dict[str, int] = {  # unapproved synthetic values (no production threshold)
    "max_record_bytes": 1 << 16,
    "max_head_bytes": 4096,
    "max_lines": 1000,
}
FROZEN: Any = frozen_d89.load("record")


def _record(tmp_path: Path) -> tuple[Path, list[bytes], list[bytes]]:
    """A genuine record: genesis and two events; its LF-ended lines and the
    head after each line."""
    path = tmp_path / "ds.log"
    record = SupervisorRecord.create(path, KEY)
    heads = [head_path(path).read_bytes()]
    try:
        for n in range(2):
            record.append({"kind": "event", "n": n})
            heads.append(head_path(path).read_bytes())
    finally:
        record.close()
    return path, path.read_bytes().split(b"\n")[:-1], heads


def _join(lines: list[bytes], seps: list[bytes], tail: bytes = b"") -> bytes:
    return b"".join(line + sep for line, sep in zip(lines, seps, strict=True)) + tail


def _outcome(call: Any) -> tuple[str, Any]:
    try:
        return "ok", call()
    except Exception as exc:  # noqa: BLE001 -- the type and message are compared
        return type(exc).__name__, str(exc)


def test_d91_a_the_effective_uid_is_recorded() -> None:
    print(f"\nD91-A euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d91_a_the_d90_reproduction(tmp_path: Path) -> None:
    """A genuine signed genesis and two events separated by standalone CRs:
    one LF, three complete lines. Frozen D89 accepts it under ``max_lines=1``
    (the defect); now it is a limit error before any parsing."""
    path, lines, heads = _record(tmp_path)
    data = _join(lines, [b"\r", b"\r", b"\n"])
    assert data.count(b"\n") == 1
    assert len(data.splitlines()) == 3
    path.write_bytes(data)
    assert SupervisorRecord.inspect(path, KEY)[1] == [
        {"kind": "event", "n": 0},
        {"kind": "event", "n": 1},
    ]  # a legacy-accepted format: the path API parses three lines
    limits = dict(LIMITS, max_lines=1)
    frozen = FROZEN.SupervisorRecord.verify_bytes(data, heads[-1], KEY, **limits)
    assert len(frozen[1]) == 2  # D90-01: frozen D89 parsed three lines past max_lines=1
    with pytest.raises(sr.SupervisorRecordLimitError, match="the record exceeds 1 lines"):
        SupervisorRecord.verify_bytes(data, heads[-1], KEY, **limits)


SEPARATORS = {
    "lf": [b"\n", b"\n", b"\n"],
    "crlf": [b"\r\n", b"\r\n", b"\r\n"],
    "standalone-cr": [b"\r", b"\r", b"\n"],
    "mixed": [b"\r\n", b"\r", b"\n"],
    "mixed-cr-before-crlf": [b"\r", b"\r\n", b"\n"],
}


@pytest.mark.parametrize("name", list(SEPARATORS))
def test_d91_a_the_limit_is_the_parsed_line_count(tmp_path: Path, name: str) -> None:
    """LF, CRLF, standalone CR and mixed separators: exactly at the limit is
    verified (the same result as the path API and as frozen D89 without a
    limit), one line over is a limit error."""
    path, lines, heads = _record(tmp_path)
    data = _join(lines, SEPARATORS[name])
    path.write_bytes(data)
    legacy = SupervisorRecord.inspect(path, KEY)
    assert legacy == FROZEN.SupervisorRecord.inspect(path, KEY)  # path API: unchanged
    assert SupervisorRecord.verify_bytes(data, heads[-1], KEY, **dict(LIMITS, max_lines=3)) == (
        legacy
    )
    with pytest.raises(sr.SupervisorRecordLimitError, match="the record exceeds 2 lines"):
        SupervisorRecord.verify_bytes(data, heads[-1], KEY, **dict(LIMITS, max_lines=2))


def test_d91_a_a_partial_tail_is_not_counted(tmp_path: Path) -> None:
    """An incomplete final record: bytes after the last LF (CRs included)
    are a partial tail the parser never parses; they are not lines."""
    path, lines, heads = _record(tmp_path)
    data = lines[0] + b"\r" + lines[1] + b"\n" + lines[2][:20] + b"\r" + b"x"
    path.write_bytes(data)
    head_path(path).write_bytes(heads[1])  # the head names the last complete line
    legacy = SupervisorRecord.inspect(path, KEY)
    assert legacy[2] is True  # a partial last line, reported
    assert legacy == FROZEN.SupervisorRecord.inspect(path, KEY)
    got = SupervisorRecord.verify_bytes(data, heads[1], KEY, **dict(LIMITS, max_lines=2))
    assert got == legacy
    with pytest.raises(sr.SupervisorRecordLimitError, match="the record exceeds 1 lines"):
        SupervisorRecord.verify_bytes(data, heads[1], KEY, **dict(LIMITS, max_lines=1))


@pytest.mark.parametrize(
    ("data", "lines"),
    [
        (b"", 0),
        (b"\n", 1),
        (b"\r\n", 1),
        (b"\r", 0),  # no LF: everything is a partial tail
        (b"\n\n\n", 3),
        (b"\r\r\n", 2),
        (b"x\r\ny\n\rz", 2),
    ],
)
def test_d91_a_empty_input_and_empty_lines_are_counted_as_the_parser_does(
    data: bytes, lines: int
) -> None:
    """Empty lines are lines (the parser then fails on them); empty input
    has none. The same outcome as frozen D89 once the limit is not hit."""
    assert sr._complete_lines(data) == lines
    head = b"{}"
    new = _outcome(lambda: SupervisorRecord.verify_bytes(data, head, KEY, **LIMITS))
    old = _outcome(lambda: FROZEN.SupervisorRecord.verify_bytes(data, head, KEY, **LIMITS))
    assert new == old
    if lines:
        over = dict(LIMITS, max_lines=lines - 1) if lines > 1 else None
        if over is not None:
            with pytest.raises(sr.SupervisorRecordLimitError):
                SupervisorRecord.verify_bytes(data, head, KEY, **over)


def test_d91_a_the_count_matches_the_parser_for_every_short_input() -> None:
    """Every input of up to 6 bytes over LF, CR, a letter and the bytes that
    ``str.splitlines`` (but not ``bytes.splitlines``) treats as boundaries."""
    alphabet = [b"\n", b"\r", b"a", b"\x0b", b"\x1c", b"\x85"]
    checked = 0
    for size in range(7):
        for parts in itertools.product(alphabet, repeat=size):
            data = b"".join(parts)
            good = data[: data.rfind(b"\n") + 1]
            assert sr._complete_lines(data) == len(good.splitlines()), data
            checked += 1
    assert checked == sum(6**n for n in range(7))


def test_d91_a_the_line_limit_is_checked_before_any_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, lines, heads = _record(tmp_path)
    data = _join(lines, SEPARATORS["standalone-cr"])

    class Forbidden:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"parsed before the line limit: json.{name}")

    monkeypatch.setattr(sr, "json", Forbidden())
    try:
        with pytest.raises(sr.SupervisorRecordLimitError, match="exceeds 2 lines"):
            SupervisorRecord.verify_bytes(data, heads[-1], KEY, **dict(LIMITS, max_lines=2))
    finally:
        monkeypatch.undo()


def test_d91_a_validation_is_unchanged_for_cr_separated_records(tmp_path: Path) -> None:
    """MAC, chain, record identity and head checks still apply: a changed
    event behind a CR fails its MAC, as in frozen D89 and the path API."""
    path, lines, heads = _record(tmp_path)
    doc = json.loads(lines[1])
    doc["event"]["n"] = 7
    changed = json.dumps(doc, sort_keys=True).encode()
    data = _join([lines[0], changed, lines[2]], SEPARATORS["standalone-cr"])
    path.write_bytes(data)
    new = _outcome(lambda: SupervisorRecord.verify_bytes(data, heads[-1], KEY, **LIMITS))
    assert new == ("SupervisorRecordError", "line 1 fails its MAC")
    assert new == _outcome(lambda: SupervisorRecord.inspect(path, KEY))
    assert new == _outcome(
        lambda: FROZEN.SupervisorRecord.verify_bytes(data, heads[-1], KEY, **LIMITS)
    )
    other = heads[-1].replace(b'"record_id": "', b'"record_id": "0')
    assert _outcome(lambda: SupervisorRecord.verify_bytes(data, other, KEY, **LIMITS)) == (
        _outcome(lambda: FROZEN.SupervisorRecord.verify_bytes(data, other, KEY, **LIMITS))
    )
