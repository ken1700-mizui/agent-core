"""D123 (W-C3a, W62 S-1..S-3), widened by D125 (P128 #2): what the formal
acceptance does to files.

Six measures, all kept while a stage flag is up and none filtered by path (a
read through ``/proc/self/fd/N/...``, a name relative to a descriptor and a
descriptor itself are all kept and classified afterwards):

1. audit events (``sys.addaudithook``) of the file system kinds
   (``_PREFIXES``);
2. the os functions with no audit event, wrapped in ``os`` (``_WRAPPED``):
   the stat family, ``access``, ``readlink`` and the descriptor reads and
   copies (``read``, ``pread``, ``readv``, ``preadv``, ``sendfile``,
   ``copy_file_range``, ``splice``, ...), which read a descriptor opened
   before the stage without any event;
3. calls (``sys.monitoring`` CALL, D125): a call from Python code to one of
   those os functions however it was bound, and every call whose first
   argument or bound object is a file object over a real file
   (``io.FileIO`` below it, not the standard streams), an ``mmap``, a
   ``DirEntry`` or a ``scandir`` iterator -- a file object, a map or a
   directory opened BEFORE the stage is counted when it is used in it;
4. sqlite (D125): a call on a connection not opened as ``:memory:`` while
   measured (``sqlite3.use``), and an ``ATTACH`` of a file on any connection
   used in the stage (``sqlite3.attach``, through the connection's trace
   callback);
5. descriptor positions (D125): a regular file or directory descriptor held
   across the stage whose position moved (``fd.pos``: a read by iteration,
   which makes no call);
6. maps (D125): a file mapping held at the stage's start or end that is not
   the interpreter's own (``mmap.held``: a slice of a map made before).

The stage flags: ``formal`` for the whole ``formal_acceptance`` (S-2) and
``use`` for the use of the verified evidence (S-1): the ``use`` callable the
C6 pipeline is given (``Pipeline.consume``) when the formal path is the C6
pipeline, else (the tree before W-C3) ``e6_trust._accept``. The record says
which one was wrapped. What none of the six sees (a read by C code that holds
its own descriptor, a subscription of a map made and dropped inside a call
from C) is listed in docs/reviews/D125_P128_AND_WC4.md. Synthetic only.
"""

from __future__ import annotations

import errno
import io
import mmap
import os
import re
import sqlite3
import stat
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from support import e6_c6 as c6
from support import e6_trust as trust

# the file system audit events (CPython 3.12) -- every one is kept
_PREFIXES = ("open", "os.", "shutil.", "tempfile.", "sqlite3.", "fcntl.", "mmap.", "glob.",
             "subprocess.", "pathlib.", "ctypes.")  # fmt: skip
_IGNORED = frozenset({"os.getenv", "os.putenv", "os.unsetenv", "os.kill", "os.getpid"})
_CODE = (".py", ".pyc", ".so", ".pth", ".pyi")
MEMORY = frozenset({":memory:"})

_state: dict[str, Any] = {
    "stages": [], "log": [], "busy": False, "on": False, "entered": [],
    "connections": [], "watched": [], "pending": None, "tool": None, "deserialize": 0,
}  # fmt: skip


def _kept(event: str) -> bool:
    return event.startswith(_PREFIXES) and event not in _IGNORED


def _target(args: tuple[Any, ...]) -> str:
    target = args[0] if args else None
    if isinstance(target, bool) or target is None:
        return repr(target)
    if isinstance(target, int):
        return f"<fd {target}>"
    if isinstance(target, (str, bytes, os.PathLike)):
        return os.fsdecode(target)
    return "<object " + type(target).__name__ + ">"


def _note(event: str, args: tuple[Any, ...]) -> None:
    if not _state["on"] or not _state["stages"] or _state["busy"]:
        return
    _state["busy"] = True
    try:
        _state["log"].append((tuple(_state["stages"]), event, _target(args)))
    finally:
        _state["busy"] = False


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if event == "sqlite3.connect" and _state["on"]:
        _state["pending"] = args[0] if args else None
    elif event == "sqlite3.connect/handle" and _state["on"] and args:
        _state["connections"].append((args[0], _state["pending"]))  # measure 4
    if _kept(event):
        _note(event, args)


sys.addaudithook(_hook)  # once per process; recording only while ``_state["on"]``

_WRAPPED = ("stat", "lstat", "access", "readlink", "read", "pread", "fstat", "lseek",
            "readv", "preadv", "sendfile", "copy_file_range", "splice", "statvfs",
            "fstatvfs", "getxattr", "listxattr")  # fmt: skip
_REAL: dict[str, Callable[..., Any]] = {name: getattr(os, name) for name in _WRAPPED}
_REAL_IDS: dict[int, str] = {id(f): name for name, f in _REAL.items()}
_OWN_FSTAT, _OWN_READLINK = os.fstat, os.readlink  # the measure's own reads (5, 6)


def _wrapper(name: str) -> Callable[..., Any]:
    real = _REAL[name]

    def wrapped(target: Any, *a: Any, **k: Any) -> Any:
        label = f"os.{name}" + ("(dir_fd)" if k.get("dir_fd") is not None else "")
        _note(label, (target,))
        return real(target, *a, **k)

    return wrapped


# ---------------------------------------------------------------- 3. calls
_TOOL_IDS = (3, 5, 2)  # sys.monitoring tools free here (4 is the fault injectors')
with os.scandir(os.path.dirname(__file__)) as _it:
    _SCANDIR = type(_it)
_ATTACH = re.compile(r"^\s*ATTACH\s+(?:DATABASE\s+)?(?:(['\"])(.*?)\1)?", re.IGNORECASE)
_DESERIALIZE = re.compile(r"ATTACH x AS '[^']*'")
_MEMORY_DB = ("", ":memory:")


def _std_streams() -> set[int]:
    out: set[int] = set()
    for s in (sys.stdin, sys.stdout, sys.stderr, sys.__stdin__, sys.__stdout__, sys.__stderr__):
        out.update(id(x) for x in _chain(s))
    return out


def _chain(obj: Any) -> list[Any]:
    """A file object and the objects below it (``buffer``, ``raw``)."""
    out = [obj]
    for attr in ("buffer", "raw"):
        try:
            inner = getattr(out[-1], attr, None)
        except ValueError:  # a detached text wrapper reads nothing
            return out
        if inner is not None:
            out.append(inner)
    return out


def _file_target(obj: Any) -> Any:
    """What a call on ``obj`` reads, or ``None`` when ``obj`` is not over a
    file (memory buffers, the standard streams, anything else)."""
    if isinstance(obj, io.IOBase):
        chain = _chain(obj)
        raw = chain[-1]
        if not isinstance(raw, io.FileIO) or id(obj) in _std_streams():
            return None
        return raw.name
    if isinstance(obj, os.DirEntry):
        return obj.path
    if isinstance(obj, (mmap.mmap, _SCANDIR)):
        return obj
    return None


def _sqlite(obj: Any) -> None:
    conn = obj if isinstance(obj, sqlite3.Connection) else obj.connection
    known = [db for c, db in _state["connections"] if c is conn]
    if not known:  # opened before the measure: what it reads is unknown
        _note("sqlite3.use", (conn,))
    elif os.fsdecode(known[0]) not in _MEMORY_DB:
        _note("sqlite3.use", (known[0],))
    if not any(c is conn for c in _state["watched"]):
        _state["watched"].append(conn)
        conn.set_trace_callback(_statement)


def _connection_method(fn: Any, conn: Any) -> bool:
    """A call of the connection's own method (a connection that is still
    being made is handed to Python code by its constructor: not yet one)."""
    owner = getattr(fn, "__objclass__", None)
    return getattr(fn, "__self__", None) is conn or (
        isinstance(owner, type) and issubclass(owner, sqlite3.Connection)
    )


def _statement(sql: str) -> None:
    m = _ATTACH.match(sql)
    if m is None:
        return
    if _state["deserialize"] and _DESERIALIZE.fullmatch(sql):
        _state["deserialize"] -= 1  # SQLite's statement for Connection.deserialize
        return
    name = m.group(2)
    if name is None:  # not a quoted file name: the statement itself
        _note("sqlite3.attach", (sql,))
    elif name not in _MEMORY_DB and not name.startswith("file::memory:"):
        _note("sqlite3.attach", (name,))


def _on_call(code: Any, offset: int, fn: Any, arg0: Any) -> None:
    if not _state["on"] or not _state["stages"] or _state["busy"] or code.co_filename == __file__:
        return
    # an error here is raised into the measured code: the test fails (closed side)
    name = _REAL_IDS.get(id(fn))
    if name is not None and _REAL.get(name) is fn:  # an os function however bound
        _note(f"os.{name}", (arg0,))
        return
    for obj in (arg0, getattr(fn, "__self__", None)):
        if isinstance(obj, sqlite3.Cursor) or (
            isinstance(obj, sqlite3.Connection) and _connection_method(fn, obj)
        ):
            if getattr(fn, "__name__", "") == "deserialize":
                _state["deserialize"] += 1  # its own "ATTACH x AS ..." is of memory
            _sqlite(obj)
            return
        target = _file_target(obj)
        if target is not None:
            _note("call:" + getattr(fn, "__qualname__", type(fn).__name__), (target,))
            return


def _monitor(on: bool) -> None:
    mon = sys.monitoring
    if on:
        free = [i for i in _TOOL_IDS if mon.get_tool(i) is None]
        if not free:
            raise RuntimeError("no free sys.monitoring tool for the use measure")
        _state["tool"] = free[0]
        mon.use_tool_id(free[0], "e6_use_trace")
        mon.register_callback(free[0], mon.events.CALL, _on_call)
        mon.set_events(free[0], mon.events.CALL)
    elif _state["tool"] is not None:
        tool, _state["tool"] = _state["tool"], None
        mon.set_events(tool, 0)
        mon.register_callback(tool, mon.events.CALL, None)
        mon.free_tool_id(tool)


# ------------------------------------------------ 5 and 6. what a stage holds
_SYSTEM = tuple(
    {"/usr/", "/lib/", "/lib64/", "/etc/", "/bin/", "/sbin/", "/opt/", "/dev/", "/proc/",
     "/sys/", "/memfd:"} | {os.path.join(p, "") for p in (sys.prefix, sys.base_prefix,
                                                         sys.exec_prefix)}
)  # fmt: skip


def _held() -> tuple[dict[int, tuple[Any, ...]], set[str]]:
    """The regular file and directory descriptors (position, identity, path)
    and the file mappings that are not the interpreter's own."""
    std: set[tuple[int, int]] = set()
    for fd in (0, 1, 2):
        try:
            st = _OWN_FSTAT(fd)
        except OSError:  # a standard descriptor that is closed is no stream
            continue
        std.add((st.st_dev, st.st_ino))
    fds: dict[int, tuple[Any, ...]] = {}
    for entry in os.listdir("/proc/self/fd"):
        fd = int(entry)
        try:
            st = _OWN_FSTAT(fd)
            path = _OWN_READLINK(f"/proc/self/fd/{fd}")
            with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as f:
                pos = int(f.readline().split()[1])
        except OSError as exc:
            if exc.errno not in (errno.EBADF, errno.ENOENT):  # gone: the listing's own
                raise
            continue
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)) or fd <= 2:
            continue
        if (st.st_dev, st.st_ino) in std or kind(path) == "code":
            continue
        fds[fd] = (pos, st.st_dev, st.st_ino, path)
    maps: set[str] = set()
    with open("/proc/self/maps", encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            parts = line.split(maxsplit=5)
            path = parts[5].strip() if len(parts) == 6 else ""
            if path.startswith("/") and not path.startswith(_SYSTEM) and kind(path) != "code":
                maps.add(path)
    return fds, maps


def _snapshot() -> tuple[dict[int, tuple[Any, ...]], set[str]]:
    _state["busy"] = True
    try:
        return _held()
    finally:
        _state["busy"] = False


def _compare(before: tuple[dict[int, tuple[Any, ...]], set[str]]) -> None:
    fds, maps = before
    after_fds, after_maps = _snapshot()
    for fd, (pos, dev, ino, path) in sorted(fds.items()):
        now = after_fds.get(fd)
        if now is not None and now[1:3] == (dev, ino) and now[0] != pos:
            _note("fd.pos", (path,))
    for path in sorted(maps | after_maps):
        _note("mmap.held", (path,))


def kind(target: str) -> str:
    """A recorded target's class: code, memory, descriptor, proc-fd,
    descriptor-relative, absolute (a path)."""
    if target.endswith(_CODE) or "site-packages" in target or "/__pycache__" in target:
        return "code"
    if target in MEMORY:
        return "memory"
    if target.startswith("<fd "):
        return "descriptor"
    if target.startswith("<object "):
        return "object"
    if target.startswith("/proc/self/fd/") or target.startswith("/dev/fd/"):
        return "proc-fd"
    if target.startswith("/"):
        return "absolute"
    return "descriptor-relative"


class Trace:
    def __init__(self, wrapped: str) -> None:
        self.wrapped = wrapped  # which use was wrapped (see the module text)

    @property
    def log(self) -> list[tuple[tuple[str, ...], str, str]]:
        return list(_state["log"])

    def ops(self, stage: str) -> list[tuple[str, str]]:
        """Every operation of ``stage`` on anything but code (the evidence
        files' operations: C5's ``:memory:`` included -- see ``evidence``)."""
        return [(e, t) for s, e, t in _state["log"] if stage in s and kind(t) != "code"]

    def evidence(self, stage: str) -> list[tuple[str, str]]:
        """The operations of ``stage`` on files: all but code and C5's
        ``sqlite3.connect(":memory:")`` -- that event and the
        ``sqlite3.connect/handle`` event of the same connection, which
        immediately follows it (its target is the connection object)."""
        out: list[tuple[str, str]] = []
        memory = False
        for e, t in self.ops(stage):
            if e == "sqlite3.connect" and kind(t) == "memory":
                memory = True
                continue
            if e == "sqlite3.connect/handle" and memory:
                memory = False
                continue
            memory = False
            out.append((e, t))
        return out

    def entered(self, stage: str) -> int:
        """How many times ``stage`` was entered (the wrap took effect)."""
        return list(_state["entered"]).count(stage)

    def counted(self, stage: str) -> Counter[str]:
        return Counter(kind(t) for _, t in self.evidence(stage))


@contextmanager
def stage(name: str) -> Iterator[None]:
    active = bool(_state["on"])
    before = None
    if active:
        _state["entered"].append(name)
        if not _state["stages"]:
            _monitor(True)
        before = _snapshot()
    _state["stages"].append(name)
    try:
        yield
    finally:
        try:
            if before is not None:
                _compare(before)
        finally:
            _state["stages"].remove(name)
            if not _state["stages"]:
                _monitor(False)


def install(monkeypatch: pytest.MonkeyPatch) -> Trace:
    """Wrap the stat family, the descriptor reads and the use; record."""
    for name in _WRAPPED:
        monkeypatch.setattr(os, name, _wrapper(name))
    _state.update(stages=[], log=[], busy=False, on=False, entered=[], connections=[],
                  watched=[], pending=None, deserialize=0)  # fmt: skip
    monkeypatch.setitem(_state, "on", True)  # off again at the test's end
    if _formal_is_c6():
        real_consume = c6.Pipeline.consume

        def consume(self: Any, evidence: object, use: Callable[[Any], Any]) -> Any:
            def traced(lease: Any) -> Any:
                with stage("use"):
                    return use(lease)

            return real_consume(self, evidence, traced)

        monkeypatch.setattr(c6.Pipeline, "consume", consume)
        wrapped = "e6_c6.Pipeline.consume(use)"
    else:
        real_accept = trust._accept  # type: ignore[attr-defined]  # the tree before W-C3 only

        def accept(*a: Any, **k: Any) -> Any:
            with stage("use"):
                return real_accept(*a, **k)

        monkeypatch.setattr(trust, "_accept", accept)
        wrapped = "e6_trust._accept"
    real_formal = trust.formal_acceptance

    def formal(*a: Any, **k: Any) -> Any:
        with stage("formal"):
            return real_formal(*a, **k)

    monkeypatch.setattr(trust, "formal_acceptance", formal)
    return Trace(wrapped)


def stop() -> None:
    _state["on"] = False
    _state["connections"] = []  # the measure's references to connections
    _state["watched"] = []


def _formal_is_c6() -> bool:
    from support import e6_launcher as lm

    return hasattr(lm, "acceptance_pipeline")


def roots_in(entries: list[tuple[str, str]], root: Path) -> list[tuple[str, str]]:
    """The entries naming a path under ``root`` (for the reports only)."""
    r = os.fspath(root)
    return [(e, t) for e, t in entries if t.startswith(r)]
