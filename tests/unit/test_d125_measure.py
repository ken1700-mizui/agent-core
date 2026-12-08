"""D125 work 1 #2 (P128 #2, LOW): the use-stage measure counts every way of
reading a file the P128 review found uncounted, and each part of the measure
is pinned by a test of its own (P128's surviving measure mutants P20e,
P20f-{mmap,subprocess,pathlib,shutil,glob} and P20g; the table is in
docs/reviews/D125_P128_AND_WC4.md).

M: inside ``tr.stage("use")`` one way of reading (or naming) a file per case;
   the EXACT event the measure part gives must be in ``trace.evidence("use")``
   (not merely something: a case must fail when its own part is removed).
C: controls: what is not a file operation is not counted.
S-4b: the AST check of S-4 with the reading calls (P128's mutant PA reads the
   record through file objects opened when the bundle was made).
Synthetic only.
"""

from __future__ import annotations

import contextlib
import ctypes
import fcntl
import glob
import io
import mmap
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from support import e6_use_trace as tr

sys.path.insert(0, str(Path(__file__).parent))
import test_d123_wc3a as d123  # type: ignore[import-not-found]  # S-4's AST walk

_DATA = b"evidence-bytes" * 300
_EARLY_PREAD = os.pread  # bound before any measure is installed (``from os import pread``)


@dataclass(frozen=True)
class Case:
    """``before(d)`` runs after the measure is installed and outside the
    stage (it may hold something open: closed afterwards); ``during(d, held)``
    runs in the use stage; the expected ``(event, target)`` (``None``: any
    target) must be counted."""

    before: Callable[[Path], Any]
    during: Callable[[Path, Any], Any]
    event: str
    target: Callable[[Path, Any], str | None] | None


def _fd(d: Path) -> int:
    return os.open(d / "f", os.O_RDONLY)


def _fobj(d: Path) -> Any:
    return open(d / "f", "rb")  # held across the stage on purpose


def _path(name: str = "f") -> Callable[[Path, Any], str]:
    return lambda d, h: os.fspath(d / name)


def _fd_target(d: Path, h: Any) -> str:
    return f"<fd {h}>"


def _any(d: Path, h: Any) -> None:
    return None


def _nothing(d: Path) -> tuple[()]:
    return ()


def _readv(d: Path, h: int) -> bytes:
    b = bytearray(100)
    os.readv(h, [b])
    return bytes(b)


def _preadv(d: Path, h: int) -> bytes:
    b = bytearray(100)
    os.preadv(h, [b], 0)
    return bytes(b)


def _sendfile(d: Path, h: int) -> int:
    r, w = os.pipe()
    try:
        return os.sendfile(w, h, 0, 100)
    finally:
        os.close(r)
        os.close(w)


def _splice(d: Path, h: int) -> int:
    r, w = os.pipe()
    try:
        return os.splice(h, w, 100)
    finally:
        os.close(r)
        os.close(w)


def _two_fds(d: Path) -> tuple[int, int]:
    return _fd(d), os.open(d / "g", os.O_WRONLY | os.O_CREAT, 0o600)


def _mapped_before(d: Path) -> tuple[Any, mmap.mmap]:
    f = _fobj(d)
    return f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)


def _map_in_stage(d: Path, h: int) -> bytes:
    with mmap.mmap(h, 0, access=mmap.ACCESS_READ) as m:
        return m[:100]


def _iterate(d: Path, h: Any) -> int:
    n = 0
    for line in h:  # FOR_ITER: no call is made
        n += len(line)
    return n


def _bound_before(d: Path) -> tuple[Any, Callable[..., bytes]]:
    f = _fobj(d)
    return f, f.read


def _entry_stat(d: Path, it: Any) -> int:
    return sum(e.stat().st_size for e in it)


def _memory_conn(d: Path) -> sqlite3.Connection:
    return sqlite3.connect(":memory:")


def _attach(d: Path, c: sqlite3.Connection) -> None:
    c.execute(f"ATTACH DATABASE '{d / 'y.db'}' AS other")
    c.execute("CREATE TABLE other.t(x)")


def _attach_script(d: Path, c: sqlite3.Connection) -> None:
    c.executescript(f"ATTACH DATABASE '{d / 'y.db'}' AS o; CREATE TABLE o.t(x); DETACH DATABASE o;")


def _file_conn(d: Path) -> sqlite3.Connection:
    return sqlite3.connect(d / "z.db")


def _query(d: Path, c: sqlite3.Connection) -> Any:
    return c.execute("SELECT 1").fetchall()


def _connect_in_stage(d: Path, h: Any) -> None:
    sqlite3.connect(d / "z.db").close()


def _glob_path(d: Path, h: Any) -> list[Path]:
    return list(d.glob("*"))


def _flock(d: Path, h: int) -> None:
    fcntl.flock(h, fcntl.LOCK_SH | fcntl.LOCK_NB)
    fcntl.flock(h, fcntl.LOCK_UN)


def _mkstemp(d: Path, h: Any) -> None:
    fd, _name = tempfile.mkstemp(dir=d)
    os.close(fd)


def _readlink(d: Path, h: Any) -> str:
    return os.readlink(d / "link")


def _with_link(d: Path) -> tuple[()]:
    os.symlink("f", d / "link")
    return ()


CASES: dict[str, Case] = {
    # the measure before D125 (D123), pinned by event
    "m01 open() in the stage": Case(_nothing, lambda d, h: (d / "f").read_bytes(), "open", _path()),
    "m02 os.stat in the stage": Case(_nothing, lambda d, h: os.stat(d / "f"), "os.stat", _path()),
    "m03 os.lstat": Case(_nothing, lambda d, h: os.lstat(d / "f"), "os.lstat", _path()),
    "m04 os.read of a descriptor opened before": Case(
        _fd, lambda d, h: os.read(h, 100), "os.read", _fd_target),
    "m04b os.pread": Case(_fd, lambda d, h: os.pread(h, 100, 0), "os.pread", _fd_target),
    "m04c os.fstat": Case(_fd, lambda d, h: os.fstat(h), "os.fstat", _fd_target),
    "m04e os.pread bound before the measure": Case(
        _fd, lambda d, h: _EARLY_PREAD(h, 100, 0), "os.pread", _fd_target),
    "m04d os.lseek": Case(_fd, lambda d, h: os.lseek(h, 0, 0), "os.lseek", _fd_target),
    "P20e os.access (wrapped)": Case(
        _nothing, lambda d, h: os.access(d / "f", os.R_OK), "os.access", _path()),
    "P20e os.readlink (wrapped)": Case(_with_link, _readlink, "os.readlink", _path("link")),
    "P20f-mmap mmap made in the stage (audit mmap.)": Case(
        _fd, _map_in_stage, "mmap.__new__", _fd_target),
    "P20f-subprocess a child reads the file (audit subprocess.)": Case(
        _nothing,
        lambda d, h: subprocess.run(["/bin/cat", str(d / "f")], capture_output=True, check=True),
        "subprocess.Popen", lambda d, h: "/bin/cat"),
    "P20f-pathlib Path.glob (audit pathlib.)": Case(
        _nothing, _glob_path, "pathlib.Path.glob", lambda d, h: os.fspath(d)),
    "P20f-shutil shutil.copyfile (audit shutil.)": Case(
        _nothing, lambda d, h: shutil.copyfile(d / "f", d / "c"), "shutil.copyfile", _path()),
    "P20f-glob glob.glob (audit glob.)": Case(
        _nothing, lambda d, h: glob.glob(str(d / "*")), "glob.glob", lambda d, h: str(d / "*")),
    "P20g sqlite3.connect(file) in the stage (evidence keeps sqlite3.)": Case(
        _nothing, _connect_in_stage, "sqlite3.connect", _path("z.db")),
    "m16 os.fdopen of a descriptor opened before": Case(
        _fd, lambda d, h: os.fdopen(os.dup(h), "rb").close(), "open", None),
    "a fcntl.flock (audit fcntl.)": Case(_fd, _flock, "fcntl.flock", _fd_target),
    "a tempfile.mkstemp (audit tempfile.)": Case(_nothing, _mkstemp, "tempfile.mkstemp", _any),
    # D125: what P128 found uncounted, and its relatives
    "m05 a file object opened before, .read()": Case(
        _fobj, lambda d, h: h.read(), "call:BufferedReader.read", _path()),
    "m05b a file object opened before, iterated (no call)": Case(
        _fobj, _iterate, "fd.pos", _path()),
    "m05c a bound read made before the stage": Case(
        _bound_before, lambda d, h: h[1](), "call:BufferedReader.read", _path()),
    "m05d list(file object)": Case(_fobj, lambda d, h: list(h), "call:list", _path()),
    "m05e a file object, .readinto()": Case(
        _fobj, lambda d, h: h.readinto(bytearray(10)), "call:BufferedReader.readinto", _path()),
    "m05f a text file object, .read()": Case(
        lambda d: open(d / "f", encoding="ascii"),  # noqa: SIM115
        lambda d, h: h.read(), "call:TextIOWrapper.read", _path()),
    "m06 os.readv": Case(_fd, _readv, "os.readv", _fd_target),
    "m07 os.preadv": Case(_fd, _preadv, "os.preadv", _fd_target),
    "m08 os.sendfile (to a pipe)": Case(_fd, _sendfile, "os.sendfile", None),
    "m09 os.copy_file_range": Case(
        _two_fds, lambda d, h: os.copy_file_range(h[0], h[1], 100), "os.copy_file_range",
        lambda d, h: f"<fd {h[0]}>"),
    "m09b os.splice (to a pipe)": Case(_fd, _splice, "os.splice", _fd_target),
    "m10 a map made before, sliced (no call)": Case(
        _mapped_before, lambda d, h: h[1][:100], "mmap.held", _path()),
    "m10b a map made before, .read()": Case(
        _mapped_before, lambda d, h: h[1].read(10), "call:mmap.read", lambda d, h: "<object mmap>"),
    "m12 scandir made before, DirEntry.stat()": Case(
        lambda d: os.scandir(d), _entry_stat, "call:DirEntry.stat", None),
    "m12b scandir made before, next()": Case(
        lambda d: os.scandir(d), lambda d, h: next(h), "call:next",
        lambda d, h: "<object ScandirIterator>"),
    "m13 a :memory: connection made before, ATTACH a file": Case(
        _memory_conn, _attach, "sqlite3.attach", _path("y.db")),
    "m13b ATTACH and DETACH in one executescript": Case(
        _memory_conn, _attach_script, "sqlite3.attach", _path("y.db")),
    "m13c a file connection made before, queried": Case(
        _file_conn, _query, "sqlite3.use", _path("z.db")),
    "m17 os.statvfs": Case(_nothing, lambda d, h: os.statvfs(d / "f"), "os.statvfs", _path()),
    "m17b os.fstatvfs": Case(_fd, lambda d, h: os.fstatvfs(h), "os.fstatvfs", _fd_target),
    "m18 os.path.getsize": Case(
        _nothing, lambda d, h: os.path.getsize(d / "f"), "os.stat", _path()),
    "m19 ctypes (audit ctypes.)": Case(
        _nothing, lambda d, h: ctypes.CDLL(None), "ctypes.dlopen", _any),
}  # fmt: skip


def _close(held: Any) -> None:
    for h in held if isinstance(held, tuple) else (held,):
        if isinstance(h, int):
            os.close(h)
        elif callable(h) and not hasattr(h, "close"):
            continue  # a bound method: its file is closed with it
        else:
            h.close()


@contextlib.contextmanager
def _measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: Callable[[Path], Any]
) -> Iterator[tuple[tr.Trace, Path, Any]]:
    d = tmp_path / "retained"
    d.mkdir()
    (d / "f").write_bytes(_DATA)
    trace = tr.install(monkeypatch)
    held = before(d)
    try:
        yield trace, d, held
    finally:
        tr.stop()
        _close(held)


@pytest.mark.parametrize("label", sorted(CASES))
def test_m_the_measure_counts_each_way_of_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, label: str
) -> None:
    case = CASES[label]
    with _measured(tmp_path, monkeypatch, case.before) as (trace, d, held):
        with tr.stage("use"):
            case.during(d, held)
        want = case.target(d, held) if case.target is not None else None
    found = trace.evidence("use")
    assert any(e == case.event and (want is None or t == want) for e, t in found), (
        case.event, want, found)  # fmt: skip


def test_m_a_connection_opened_before_the_measure_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m13d: a connection the measure did not see opened: what it reads is
    unknown, so its use is counted."""
    c = sqlite3.connect(tmp_path / "early.db")
    try:
        trace = tr.install(monkeypatch)
        with tr.stage("use"):
            c.execute("SELECT 1").fetchall()
        tr.stop()
    finally:
        c.close()
    found = trace.evidence("use")
    assert found, found
    assert {e for e, _ in found} == {"sqlite3.use"}, found


def test_c_what_is_not_a_file_operation_is_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C: memory buffers, bytes, the standard streams, C5's ``:memory:``
    connection made in the stage and its queries are not counted; the stage's
    measure is off again outside it (a read after it is not counted). (A map
    is always counted, an anonymous one too: the measure cannot tell them
    apart from the object, so it counts on the closed side.)"""
    d = tmp_path / "retained"
    d.mkdir()
    (d / "f").write_bytes(_DATA)
    trace = tr.install(monkeypatch)
    with tr.stage("use"):
        buf = io.BytesIO(_DATA)
        buf.read(10)
        io.StringIO("x").read()
        bytes(_DATA).find(b"x")
        print("a line to the standard output")
        sys.stderr.write("")
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE t(x)")
        c.executescript("INSERT INTO t VALUES (1); ATTACH DATABASE ':memory:' AS m;")
        c.execute("SELECT * FROM t").fetchall()
        c.close()
    os.stat(d / "f")
    tr.stop()
    found = trace.evidence("use")
    assert found == [], found
    assert trace.ops("use").count(("sqlite3.connect", ":memory:")) == 1
    assert sys.monitoring.get_tool(3) is None  # the measure's tool is given back


_READ_CALLS = frozenset({
    "read", "readinto", "readline", "readlines", "seek", "pread", "readv", "preadv",
    "sendfile", "copy_file_range", "splice", "mmap", "scandir", "listdir", "fdopen",
    "verify_bytes", "connect", "fileno", "dup",
})  # fmt: skip


def test_s_4b_the_verified_use_makes_no_reading_call() -> None:
    """S-4b (D125): no function reachable from ``_accept_verified`` calls a
    reader of files or descriptors by name (AST): the use reads only the
    lease's bytes (P128's mutant PA reads the record and its head through
    file objects opened when the bundle was made)."""
    seen, funcs = d123._reachable("e6_cases._accept_verified")
    found: list[str] = []
    for key in sorted(seen):
        for node in d123.ast.walk(funcs[key]):
            if isinstance(node, d123.ast.Call):
                f = node.func
                called = f.id if isinstance(f, d123.ast.Name) else f.attr if isinstance(
                    f, d123.ast.Attribute) else ""  # fmt: skip
                if called in _READ_CALLS:
                    found.append(f"{key}: {called}(")
    assert len(seen) > 5, sorted(seen)
    assert found == [], found
