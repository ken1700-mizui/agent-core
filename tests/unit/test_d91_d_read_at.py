"""D91-D (C2, OD-87-6): descriptor-relative, bounded acquisition of a file.

``read_at(dir_fd, name, what, *, limit, policy, expected=None,
dir_identity=None) -> AcquiredBytes`` reads ONE entry of a directory the
caller already holds open (a trusted, BORROWED descriptor that is never
closed here). The contract tested here:

- arguments: ``dir_fd`` an int; ``name`` ONE path component (not empty, not
  ``.``/``..``, no ``/``, no NUL; else ``ValueError``); ``limit`` an int of at
  least 1; ``policy`` an injected ``OwnershipPolicy`` (owner uid and the
  permission bits that must be clear: no default, not an approved value);
- the directory descriptor is a directory, and the expected one when
  ``dir_identity`` is given;
- the entry is looked up without following a link, must be a regular file
  (a link, directory, FIFO or socket is refused WITHOUT being opened), is
  opened relative to ``dir_fd`` with ``O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC``, and
  the opened file must be the inode looked up, have one link, the policy's
  owner and no forbidden permission bit, and be ``expected`` when given;
- at most ``limit`` bytes: a larger size is refused before reading; growth
  past the limit while reading is refused; short reads are continued;
- after reading, the file's identity, size and times are those it had when
  opened, and the directory entry still names it: growth, truncation and
  replacement are refused;
- every failure is ``SupervisorRecordError`` (``SupervisorRecordLimitError``
  for the bounds), and the internally opened descriptor is closed on every
  exit.

Not claimed (documented): an open descriptor does not freeze the file's
contents, and equal metadata before and after does not prove that no
same-UID writer changed and restored it in between; the directory must be
trusted and its producer must cooperate. ``O_NONBLOCK`` is not an I/O
deadline. Fixtures are small files in ``tmp_path``; a FIFO and a directory
are made there, never a device node (and no socket: the test environment
blocks sockets).
"""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr

DATA = b'{"seq": 0}\n{"seq": 1}\n'
LIMIT = 4096  # a synthetic test value, not an approved threshold


def _open_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


@pytest.fixture
def where(tmp_path: Path) -> Iterator[dict[str, Any]]:
    d = tmp_path / "evidence"
    d.mkdir(mode=0o700)
    f = d / "ds.log"
    f.write_bytes(DATA)
    os.chmod(f, 0o600)
    dir_fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    before = _open_fds()
    try:
        yield {"dir": d, "file": f, "dir_fd": dir_fd, "fds": before}
        assert _open_fds() == before, "read_at left a descriptor open"
        os.fstat(dir_fd)  # the borrowed descriptor is still open
    finally:
        os.close(dir_fd)


def _policy(**change: Any) -> Any:
    fields = {"uid": os.geteuid(), "forbidden_mode": 0o077, **change}
    return sr.OwnershipPolicy(**fields)


def _read(w: dict[str, Any], name: str = "ds.log", **kwargs: Any) -> Any:
    args: dict[str, Any] = {"limit": LIMIT, "policy": _policy()}
    args.update(kwargs)
    return sr.read_at(w["dir_fd"], name, "record", **args)


def _error(call: Callable[[], Any]) -> tuple[str, str]:
    try:
        call()
    except Exception as exc:  # noqa: BLE001 -- the type and message are checked
        return type(exc).__name__, str(exc)
    raise AssertionError("no error")


class OsProxy:
    """The record module's ``os``, with ``read`` replaced."""

    def __init__(self, read: Callable[[int, int], bytes]) -> None:
        self._read = read

    def __getattr__(self, name: str) -> Any:
        return self._read if name == "read" else getattr(os, name)


def test_d91_d_the_effective_uid_is_recorded() -> None:
    print(f"\nD91-D euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d91_d_a_regular_file_is_read_with_its_identity(where: dict[str, Any]) -> None:
    got = _read(where)
    info = os.stat(where["file"])
    assert got.data == DATA
    assert got.identity == sr.FileIdentity(info.st_dev, info.st_ino)
    assert (got.size, got.mtime_ns, got.ctime_ns) == (len(DATA), info.st_mtime_ns, info.st_ctime_ns)
    assert _read(where, expected=got.identity).data == DATA
    d = os.fstat(where["dir_fd"])
    assert _read(where, dir_identity=sr.FileIdentity(d.st_dev, d.st_ino)).data == DATA


def test_d91_d_the_bytes_verify_with_c1(tmp_path: Path) -> None:
    """C2 acquires, C1 verifies: the two stay separate steps."""
    key = b"d91-record-key-0123456789abcdef!"
    path = tmp_path / "ds.log"
    record = sr.SupervisorRecord.create(path, key)
    record.append({"kind": "event"})
    record.close()
    dir_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        policy = _policy()
        data = sr.read_at(dir_fd, "ds.log", "record", limit=LIMIT, policy=policy).data
        head = sr.read_at(dir_fd, "ds.log.head", "head", limit=LIMIT, policy=policy).data
    finally:
        os.close(dir_fd)
    limits = {"max_record_bytes": LIMIT, "max_head_bytes": LIMIT, "max_lines": 16}
    assert sr.SupervisorRecord.verify_bytes(data, head, key, **limits)[1] == [{"kind": "event"}]


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("", "ValueError"),
        (".", "ValueError"),
        ("..", "ValueError"),
        ("a/b", "ValueError"),
        ("/etc/passwd", "ValueError"),
        ("ds.log/", "ValueError"),
        ("ds\x00log", "ValueError"),
        (b"ds.log", "TypeError"),
        (None, "TypeError"),
    ],
)
def test_d91_d_only_one_path_component_is_accepted(
    where: dict[str, Any], name: Any, error: str
) -> None:
    assert _error(lambda: _read(where, name))[0] == error


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"limit": 0}, "ValueError"),
        ({"limit": True}, "TypeError"),
        ({"limit": 1.0}, "TypeError"),
        ({"policy": None}, "TypeError"),
        ({"policy": (0, 0o077)}, "TypeError"),
        ({"expected": (1, 2)}, "TypeError"),
        ({"dir_identity": (1, 2)}, "TypeError"),
    ],
)
def test_d91_d_invalid_arguments_are_type_or_value_errors(
    where: dict[str, Any], change: dict[str, Any], error: str
) -> None:
    assert _error(lambda: _read(where, **change))[0] == error


def test_d91_d_invalid_policies_are_refused() -> None:
    cases: list[tuple[dict[str, Any], str]] = [
        ({"uid": -1}, "ValueError"),
        ({"uid": True}, "TypeError"),
        ({"forbidden_mode": 0o10000}, "ValueError"),
        ({"forbidden_mode": -1}, "ValueError"),
    ]
    for fields, error in cases:
        assert _error(partial(_policy, **fields))[0] == error


def test_d91_d_the_directory_descriptor_is_checked(where: dict[str, Any]) -> None:
    other = sr.FileIdentity(0, 0)
    kind, message = _error(lambda: _read(where, dir_identity=other))
    assert (kind, "is not the expected directory" in message) == ("SupervisorRecordError", True)
    fd = os.open(where["file"], os.O_RDONLY)
    try:
        policy = _policy()
        kind, message = _error(
            lambda: sr.read_at(fd, "ds.log", "record", limit=LIMIT, policy=policy)
        )
        assert (kind, "not a directory" in message) == ("SupervisorRecordError", True)
    finally:
        os.close(fd)
    assert _error(lambda: sr.read_at(-1, "x", "record", limit=LIMIT, policy=_policy()))[0] == (
        "SupervisorRecordError"
    )


def test_d91_d_a_missing_entry_is_refused(where: dict[str, Any]) -> None:
    assert _error(lambda: _read(where, "nothing")) == (
        "SupervisorRecordError",
        "the record is missing",
    )


@pytest.mark.parametrize("target", ["ds.log", "nowhere"])
def test_d91_d_a_symbolic_link_entry_is_never_followed(where: dict[str, Any], target: str) -> None:
    os.symlink(target, where["dir"] / "link")
    assert _error(lambda: _read(where, "link")) == (
        "SupervisorRecordError",
        "the record is a symbolic link",
    )


def test_d91_d_unsupported_entries_are_refused_without_being_opened(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    d = where["dir"]
    (d / "subdir").mkdir()
    os.mkfifo(d / "fifo", 0o600)  # (no socket: the test environment blocks sockets)
    opened: list[str] = []
    real_open = os.open

    def recording(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(os.fspath(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(sr, "os", OsProxyOpen(recording))
    try:
        for name in ("subdir", "fifo"):
            assert _error(partial(_read, where, name)) == (
                "SupervisorRecordError",
                "the record is not a regular file",
            )
    finally:
        monkeypatch.undo()
    assert opened == []  # refused at the lookup: a FIFO is never opened


class OsProxyOpen:
    def __init__(self, opener: Callable[..., int]) -> None:
        self._open = opener

    def __getattr__(self, name: str) -> Any:
        return self._open if name == "open" else getattr(os, name)


def test_d91_d_a_second_link_is_refused(where: dict[str, Any]) -> None:
    os.link(where["file"], where["dir"] / "second")
    assert _error(lambda: _read(where)) == (
        "SupervisorRecordError",
        "the record has more than one link",
    )


def test_d91_d_ownership_and_permissions_follow_the_injected_policy(
    where: dict[str, Any],
) -> None:
    foreign = _policy(uid=os.geteuid() + 1)
    assert _error(lambda: _read(where, policy=foreign)) == (
        "SupervisorRecordError",
        "the record is not owned by the expected user",
    )
    os.chmod(where["file"], 0o640)
    assert _error(lambda: _read(where)) == (
        "SupervisorRecordError",
        "the record has a forbidden permission bit",
    )
    assert _read(where, policy=_policy(forbidden_mode=0o007)).data == DATA  # injected


def test_d91_d_an_unexpected_identity_is_refused(where: dict[str, Any]) -> None:
    first = _read(where).identity
    os.replace(_new_file(where, b"other"), where["file"])
    assert _error(lambda: _read(where, expected=first)) == (
        "SupervisorRecordError",
        "the record is not the expected file",
    )


def _new_file(w: dict[str, Any], data: bytes) -> Path:
    p: Path = w["dir"] / "new"
    p.write_bytes(data)
    os.chmod(p, 0o600)
    return p


def test_d91_d_the_limit_is_enforced_before_reading(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(fd: int, n: int) -> bytes:
        raise AssertionError("read before the size was checked")

    monkeypatch.setattr(sr, "os", OsProxy(never))
    try:
        kind, message = _error(lambda: _read(where, limit=len(DATA) - 1))
    finally:
        monkeypatch.undo()
    assert (kind, message) == (
        "SupervisorRecordLimitError",
        f"the record exceeds {len(DATA) - 1} bytes",
    )
    assert _read(where, limit=len(DATA)).data == DATA  # exactly at the limit


def test_d91_d_an_empty_file_is_read(where: dict[str, Any]) -> None:
    where["file"].write_bytes(b"")
    assert _read(where).data == b""


def test_d91_d_short_reads_are_continued(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    sizes: list[int] = []

    def short(fd: int, n: int) -> bytes:
        sizes.append(n)
        return os.read(fd, min(n, 3))

    monkeypatch.setattr(sr, "os", OsProxy(short))
    try:
        got = _read(where)
    finally:
        monkeypatch.undo()
    assert got.data == DATA
    assert len(sizes) > len(DATA) // 3
    assert all(n <= LIMIT + 1 for n in sizes)  # never asks for more than limit + 1


def _hooked(
    monkeypatch: pytest.MonkeyPatch, after_first: Callable[[], None], step: int = 4
) -> None:
    state = {"calls": 0}

    def read(fd: int, n: int) -> bytes:
        state["calls"] += 1
        chunk = os.read(fd, min(n, step))
        if state["calls"] == 1:
            after_first()
        return chunk

    monkeypatch.setattr(sr, "os", OsProxy(read))


def test_d91_d_growth_while_reading_is_refused(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def grow() -> None:
        with open(where["file"], "ab") as f:
            f.write(b"more")

    _hooked(monkeypatch, grow)
    try:
        result = _error(lambda: _read(where))
    finally:
        monkeypatch.undo()
    assert result == ("SupervisorRecordError", "the record changed while it was read")


def test_d91_d_growth_past_the_limit_while_reading_is_a_limit_error(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def grow() -> None:
        with open(where["file"], "ab") as f:
            f.write(b"x" * 64)

    _hooked(monkeypatch, grow)
    try:
        result = _error(lambda: _read(where, limit=len(DATA) + 8))
    finally:
        monkeypatch.undo()
    assert result == (
        "SupervisorRecordLimitError",
        f"the record grew past {len(DATA) + 8} bytes while it was read",
    )


def test_d91_d_truncation_while_reading_is_refused(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _hooked(monkeypatch, lambda: os.truncate(where["file"], 2))
    try:
        result = _error(lambda: _read(where))
    finally:
        monkeypatch.undo()
    assert result == ("SupervisorRecordError", "the record changed while it was read")


def test_d91_d_replacement_while_reading_is_refused(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    replacement = _new_file(where, DATA)  # the same bytes, another inode
    _hooked(monkeypatch, lambda: os.replace(replacement, where["file"]))
    try:
        result = _error(lambda: _read(where))
    finally:
        monkeypatch.undo()
    assert result == ("SupervisorRecordError", "the record was replaced while it was read")


def test_d91_d_removal_while_reading_is_refused(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _hooked(monkeypatch, lambda: os.unlink(where["file"]))
    try:
        result = _error(lambda: _read(where))
    finally:
        monkeypatch.undo()
    assert result[0] == "SupervisorRecordError"
    assert result[1] in (
        "the record was replaced while it was read",
        "the record changed while it was read",  # its link count dropped to zero
    )


def test_d91_d_a_read_error_closes_the_descriptor(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(fd: int, n: int) -> bytes:
        raise OSError(errno.EIO, "synthetic read failure")

    monkeypatch.setattr(sr, "os", OsProxy(failing))
    try:
        kind, message = _error(lambda: _read(where))
    finally:
        monkeypatch.undo()
    assert kind == "SupervisorRecordError"
    assert "synthetic read failure" in message  # (the fixture checks the descriptors)


def test_d91_d_the_open_flags_are_descriptor_relative_and_safe(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Any, int, Any]] = []
    real_open = os.open

    def recording(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        calls.append((path, flags, kwargs.get("dir_fd")))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(sr, "os", OsProxyOpen(recording))
    try:
        assert _read(where).data == DATA
    finally:
        monkeypatch.undo()
    [(path, flags, dir_fd)] = calls
    assert (path, dir_fd) == ("ds.log", where["dir_fd"])
    for flag in (os.O_NOFOLLOW, os.O_NONBLOCK, os.O_CLOEXEC, os.O_NOCTTY):
        assert flags & flag
    assert flags & os.O_ACCMODE == os.O_RDONLY
    assert not flags & (os.O_CREAT | os.O_TRUNC | os.O_APPEND)
    assert stat.S_ISREG(os.stat(where["file"]).st_mode)
