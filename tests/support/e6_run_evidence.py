"""D125b-1 1 (P128 #1): the run's values as a material file of the retained
directory (``run-evidence.json``).

The authority writes it at bundle time from the export, with the fixed
decoder of its replay module (never from the replay's result); C6 reads,
digests, lists and consumes it like every other layout file; the formal use
rebuilds the ``RunEvidence`` from ``Lease.bytes`` and judges THAT, and only
compares the replay's ``RunEvidence`` with it (a difference is a FAIL).

The encoding is typed JSON over a CLOSED set of types:

* ``None``, ``bool``, ``int``, ``str`` as themselves; a ``float`` only when
  finite;
* ``list``, ``tuple``, ``set``, ``frozenset``, ``dict`` and ``mappingproxy``
  each under their own tag (a dict as its pairs, in order; a set sorted by
  the canonical encoding of its members);
* the dataclasses of ``_TYPES`` as ``{"$": "dc", "t": name, "f": fields}``
  with exactly their fields.

No path and no key is ever written: the only path and key fields of the
evidence (``RunEvidence.record_path`` and ``key``,
``DiagnosticSource.record_path`` and ``key``, ``P1Snapshot.path``) are left
out, and any other ``Path`` or ``bytes`` is refused. The decoder puts paths
that never name a file (under ``place``) and the authority's key in their
place. An untagged object, an unknown tag or type, a missing or extra
field, a non-finite number, or input beyond the bounds is a
``RunEvidenceError``.
"""

from __future__ import annotations

import dataclasses
import hmac
import importlib
import json
import math
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

NAME: Final = "run-evidence.json"
FORMAT: Final = "agent-core/e6-run-evidence/v1"
MAX_BYTES: Final = 1 << 26
MAX_DEPTH: Final = 64
MAX_NODES: Final = 1 << 22

# the closed set of dataclasses the run's values are made of
_TYPES: Final = (
    "support.e6_cases:RunEvidence",
    "support.e6_cases:CaseExecution",
    "support.e6_cases:Probe",
    "support.e6_cases:KillObservation",
    "support.e6_cases:P1Outcome",
    "support.e6_cases:TraceWindow",
    "support.e6_cases:DiagnosticSource",
    "support.e6_cases:AllocationObservation",
    "support.e6_cases:InboxFacts",
    "support.e6_trace:TraceEvent",
    "support.e6_trace:CpuStats",
    "support.e6_trace:SignalObservation",
    "support.e6_trace:Timeline",
    "support.e6_trace:TraceCollector",
    "support.e6_independent:IndependentExecution",
    "support.e6_independent:CpuCounters",
    "support.e6_independent:CpuTrial",
    "support.e6_independent:CpuEvidence",
    "support.e6_observations:Observation",
    "support.e6_p1_journal:P1Snapshot",
    "support.e6_evidence:Identity",
    "agent_core_supervisor.diagnostic:RequiredObservation",
)

# the path and key fields: never written, filled in by the decoder
_DROPPED: Final = {
    "support.e6_cases:RunEvidence": ("record_path", "key"),
    "support.e6_cases:DiagnosticSource": ("record_path", "key"),
    "support.e6_p1_journal:P1Snapshot": ("path",),
}


class RunEvidenceError(Exception):
    """The run's values cannot be written or read as the closed encoding."""


def _name(cls: type) -> str:
    return f"{cls.__module__}:{cls.__qualname__}"


def _resolve(name: str) -> type:
    if name not in _TYPES:
        raise RunEvidenceError(f"type {name!r} is not one of the run's value types")
    module, _, qualname = name.partition(":")
    cls = getattr(importlib.import_module(module), qualname, None)
    if not (isinstance(cls, type) and dataclasses.is_dataclass(cls) and _name(cls) == name):
        raise RunEvidenceError(f"type {name!r} does not resolve")
    return cls


def _kept(cls: type) -> tuple[str, ...]:
    dropped = _DROPPED.get(_name(cls), ())
    return tuple(f.name for f in dataclasses.fields(cls) if f.init and f.name not in dropped)


def _canonical(tree: Any) -> str:
    return json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False)  # fmt: skip


# ---------------------------------------------------------------- encoding


def _tree(value: Any, depth: int, *, ordered: bool) -> Any:
    """The tagged tree of one value. ``ordered`` False sorts dict pairs (the
    comparison's normal form; the file keeps the order)."""
    if depth > MAX_DEPTH:
        raise RunEvidenceError("the run's values are nested too deep")
    t = type(value)
    if value is None or t in (bool, int, str):
        return value
    if t is float:
        if not math.isfinite(value):
            raise RunEvidenceError("a number of the run's values is not finite")
        return {"$": "f", "v": value}
    if t in (list, tuple):
        return {"$": "l" if t is list else "t", "v": [_tree(x, depth + 1, ordered=ordered)
                                                    for x in value]}  # fmt: skip
    if t in (set, frozenset):
        members = sorted((_tree(x, depth + 1, ordered=ordered) for x in value), key=_canonical)
        return {"$": "s" if t is set else "fs", "v": members}
    if t in (dict, types.MappingProxyType):
        pairs = [[_tree(k, depth + 1, ordered=ordered), _tree(v, depth + 1, ordered=ordered)]
                 for k, v in value.items()]  # fmt: skip
        if not ordered:
            pairs.sort(key=_canonical)
        return {"$": "d" if t is dict else "mp", "v": pairs}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        name = _name(t)
        _resolve(name)
        return {
            "$": "dc",
            "t": name,
            "f": {n: _tree(getattr(value, n), depth + 1, ordered=ordered) for n in _kept(t)},
        }
    if isinstance(value, (Path, bytes, bytearray, memoryview)):
        raise RunEvidenceError(f"a {t.__name__} outside the path and key fields")
    raise RunEvidenceError(f"type {_name(t)!r} is not one of the run's value types")


def encode(evidence: Any) -> bytes:
    """The material file's bytes for one ``RunEvidence``."""
    from support.e6_cases import RunEvidence  # no import cycle at load

    if type(evidence) is not RunEvidence:
        raise RunEvidenceError("the material file holds one RunEvidence")
    data = (_canonical({"format": FORMAT, "evidence": _tree(evidence, 0, ordered=True)})
            + "\n").encode("ascii")  # fmt: skip
    if len(data) > MAX_BYTES:
        raise RunEvidenceError("the run's values are too large")
    return data


# ---------------------------------------------------------------- decoding


class _Reader:
    def __init__(self, key: bytes, place: Path) -> None:
        self._key = key
        self._place = place
        self._nodes = 0

    def _filled(self, name: str) -> dict[str, Any]:
        if name == "support.e6_cases:RunEvidence":
            return {"record_path": self._place / "record", "key": self._key}
        if name == "support.e6_cases:DiagnosticSource":
            return {"record_path": self._place / "diagnostic", "key": self._key}
        if name == "support.e6_p1_journal:P1Snapshot":
            return {"path": self._place / "p1"}
        return {}

    def value(self, tree: Any, depth: int) -> Any:
        self._nodes += 1
        if depth > MAX_DEPTH or self._nodes > MAX_NODES:
            raise RunEvidenceError("the run's values are beyond the bounds")
        if tree is None or type(tree) in (bool, int, str):
            return tree
        if type(tree) is not dict:
            raise RunEvidenceError(f"an untagged {type(tree).__name__}")
        tag = tree.get("$")
        if tag == "dc":
            return self._dataclass(tree, depth)
        if set(tree) != {"$", "v"}:
            raise RunEvidenceError(f"tag {tag!r} with other members")
        v = tree["v"]
        if tag == "f":
            if type(v) not in (int, float) or type(v) is bool or not math.isfinite(v):
                raise RunEvidenceError("a number that is not finite")
            return float(v)
        if type(v) is not list:
            raise RunEvidenceError(f"tag {tag!r} without a list")
        if tag in ("l", "t", "s", "fs"):
            items = [self.value(x, depth + 1) for x in v]
            build: Callable[[list[Any]], Any] = {"l": list, "t": tuple, "s": set,
                                                 "fs": frozenset}[tag]  # fmt: skip
            try:
                out = build(items)
            except TypeError as exc:
                raise RunEvidenceError(f"a set member that is not a value: {exc}") from exc
            if tag in ("s", "fs") and len(out) != len(items):
                raise RunEvidenceError("a set with repeated members")
            return out
        if tag in ("d", "mp"):
            mapping: dict[Any, Any] = {}
            for pair in v:
                if type(pair) is not list or len(pair) != 2:
                    raise RunEvidenceError("a mapping entry that is not a pair")
                k = self.value(pair[0], depth + 1)
                try:
                    repeated = k in mapping
                except TypeError as exc:
                    raise RunEvidenceError(f"a mapping key that is not a value: {exc}") from exc
                if repeated:
                    raise RunEvidenceError("a mapping with a repeated key")
                mapping[k] = self.value(pair[1], depth + 1)
            return mapping if tag == "d" else types.MappingProxyType(mapping)
        raise RunEvidenceError(f"unknown tag {tag!r}")

    def _dataclass(self, tree: dict[str, Any], depth: int) -> Any:
        if set(tree) != {"$", "t", "f"} or type(tree["t"]) is not str:
            raise RunEvidenceError("a dataclass entry with other members")
        cls = _resolve(tree["t"])
        given = tree["f"]
        if type(given) is not dict or set(given) != set(_kept(cls)):
            raise RunEvidenceError(f"{tree['t']}: not exactly its fields")
        kwargs = {n: self.value(given[n], depth + 1) for n in _kept(cls)}
        kwargs.update(self._filled(tree["t"]))
        try:
            return cls(**kwargs)
        except (TypeError, ValueError) as exc:
            raise RunEvidenceError(f"{tree['t']}: {exc}") from exc


def decode(data: bytes, *, key: bytes, place: Path) -> Any:
    """The ``RunEvidence`` of one material file: its path fields name files
    under ``place`` (the caller chooses a place that never holds one), its
    key fields are ``key`` (the authority's)."""
    from support.e6_cases import RunEvidence  # no import cycle at load

    if type(data) is not bytes or len(data) > MAX_BYTES:
        raise RunEvidenceError("the material file is not bounded bytes")
    if type(key) is not bytes or not key:
        raise RunEvidenceError("no key")

    def no_constants(token: str) -> Any:
        raise RunEvidenceError(f"the constant {token} is not a number")

    try:
        doc = json.loads(data.decode("ascii"), parse_constant=no_constants)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise RunEvidenceError(f"the material file is not the encoding: {exc}") from exc
    if type(doc) is not dict or set(doc) != {"format", "evidence"} or doc["format"] != FORMAT:
        raise RunEvidenceError("the material file is not of this format")
    evidence = _Reader(key, place).value(doc["evidence"], 0)
    if type(evidence) is not RunEvidence:
        raise RunEvidenceError("the material file holds no RunEvidence")
    return evidence


# ---------------------------------------------------------------- comparison


def _foreign_keys(value: Any, key: bytes, depth: int = 0) -> bool:
    """Whether a key field anywhere in ``value`` is not ``key``."""
    if depth > MAX_DEPTH:
        return True
    t = type(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        if "key" in _DROPPED.get(_name(t), ()):
            mine: object = getattr(value, "key", None)
            if not (type(mine) is bytes and hmac.compare_digest(mine, key)):
                return True
        return any(_foreign_keys(getattr(value, f.name), key, depth + 1)
                   for f in dataclasses.fields(value))  # fmt: skip
    if t in (list, tuple, set, frozenset):
        return any(_foreign_keys(x, key, depth + 1) for x in value)
    if t in (dict, types.MappingProxyType):
        return any(_foreign_keys(x, key, depth + 1) for x in value.values())
    return False


def differences(verified: Any, replayed: Any, *, key: bytes | None = None) -> tuple[str, ...]:
    """Where the replay's ``RunEvidence`` is not the verified one: the
    fields (``facts`` by its keys) whose normal forms differ, or
    ``"evidence"`` when the replay's is not a ``RunEvidence`` of the closed
    types. The path fields are not compared (never used). The key fields are
    not in the material file: with ``key`` (the authority's), a key field of
    the replay's that is another key is the difference ``"key"``."""
    from support.e6_cases import RunEvidence  # no import cycle at load

    if type(verified) is not RunEvidence:
        raise RunEvidenceError("the verified values are not a RunEvidence")
    if type(replayed) is not RunEvidence:
        return ("evidence",)
    found: list[str] = []
    if key is not None and _foreign_keys(replayed, key):
        found.append("key")
    for name in _kept(RunEvidence):
        mine, theirs = getattr(verified, name), getattr(replayed, name)
        try:
            same = _canonical(_tree(mine, 0, ordered=False)) == _canonical(
                _tree(theirs, 0, ordered=False)
            )
        except RunEvidenceError:
            same = False
        if same:
            continue
        before = len(found)
        if name == "facts" and type(mine) is type(theirs) and isinstance(mine, dict):
            keys = list(dict.fromkeys([*mine, *theirs]))
            for k in keys:
                try:
                    if (
                        k in mine
                        and k in theirs
                        and _canonical(_tree(mine[k], 0, ordered=False))
                        == _canonical(_tree(theirs[k], 0, ordered=False))
                    ):
                        continue
                except RunEvidenceError:
                    pass
                found.append(f"facts.{k}")
        if len(found) == before:
            found.append(name)
    return tuple(found)
