"""D123 (W-C3a, W62 S-1..S-3): what the formal acceptance does to files.

Every audit event of the file system kinds (``sys.addaudithook``) is kept
while a stage flag is up, WITHOUT filtering by path: a read through
``/proc/self/fd/N/...``, a name relative to a descriptor and a descriptor
itself are all kept and classified afterwards. ``os.stat``, ``os.lstat``,
``os.access`` and ``os.readlink`` have no audit event and are wrapped; so are
the descriptor reads (``os.read``, ``os.pread``, ``os.fstat``, ``os.lseek``),
which read a descriptor opened before the stage without any event.

The stage flags: ``formal`` for the whole ``formal_acceptance`` (S-2) and
``use`` for the use of the verified evidence (S-1): the ``use`` callable the
C6 pipeline is given (``Pipeline.consume``) when the formal path is the C6
pipeline, else (the tree before W-C3) ``e6_trust._accept``. The record says
which one was wrapped. Synthetic only.
"""

from __future__ import annotations

import os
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
             "subprocess.", "pathlib.")  # fmt: skip
_IGNORED = frozenset({"os.getenv", "os.putenv", "os.unsetenv", "os.kill", "os.getpid"})
_CODE = (".py", ".pyc", ".so", ".pth", ".pyi")
MEMORY = frozenset({":memory:"})

_state: dict[str, Any] = {"stages": [], "log": [], "busy": False, "on": False, "entered": []}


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
    if _kept(event):
        _note(event, args)


sys.addaudithook(_hook)  # once per process; recording only while ``_state["on"]``

_WRAPPED = ("stat", "lstat", "access", "readlink", "read", "pread", "fstat", "lseek")
_REAL: dict[str, Callable[..., Any]] = {name: getattr(os, name) for name in _WRAPPED}


def _wrapper(name: str) -> Callable[..., Any]:
    real = _REAL[name]

    def wrapped(target: Any, *a: Any, **k: Any) -> Any:
        label = f"os.{name}" + ("(dir_fd)" if k.get("dir_fd") is not None else "")
        _note(label, (target,))
        return real(target, *a, **k)

    return wrapped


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
    _state["stages"].append(name)
    if _state["on"]:
        _state["entered"].append(name)
    try:
        yield
    finally:
        _state["stages"].remove(name)


def install(monkeypatch: pytest.MonkeyPatch) -> Trace:
    """Wrap the stat family, the descriptor reads and the use; record."""
    for name in _WRAPPED:
        monkeypatch.setattr(os, name, _wrapper(name))
    _state.update(stages=[], log=[], busy=False, on=False, entered=[])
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


def _formal_is_c6() -> bool:
    from support import e6_launcher as lm

    return hasattr(lm, "acceptance_pipeline")


def roots_in(entries: list[tuple[str, str]], root: Path) -> list[tuple[str, str]]:
    """The entries naming a path under ``root`` (for the reports only)."""
    r = os.fspath(root)
    return [(e, t) for e, t in entries if t.startswith(r)]
