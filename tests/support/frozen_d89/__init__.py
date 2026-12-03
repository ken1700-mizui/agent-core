"""D91: the FROZEN D89 supervisor modules, for independent comparison.

``record.py.txt`` and ``diagnostic.py.txt`` are byte-for-byte copies of
``src/agent_core_supervisor/record.py`` and ``diagnostic.py`` at commit
``f5123031944d33f2196edb9bec8b654b81901e81`` (the frozen D89 target A).
``load`` checks each copy's git blob id against the id recorded here before
it executes it, so a comparison is always against the frozen code, never
against a second path through the changed implementation.
"""

from __future__ import annotations

import hashlib
import sys
import types
from pathlib import Path

FROZEN_COMMIT = "f5123031944d33f2196edb9bec8b654b81901e81"
BLOBS = {
    "record": "a32ef8b8e1c1b3d17eddcb243b2363bc2760ab4c",
    "diagnostic": "4ab0905c3d1aa10b77471718aff3222f60c43c47",
}
_HERE = Path(__file__).parent
_LOADED: dict[str, types.ModuleType] = {}


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\x00" % len(data) + data, usedforsecurity=False).hexdigest()


def load(name: str) -> types.ModuleType:
    """The frozen D89 module ``name`` (``record`` or ``diagnostic``)."""
    if name in _LOADED:
        return _LOADED[name]
    data = (_HERE / f"{name}.py.txt").read_bytes()
    if blob_id(data) != BLOBS[name]:
        raise AssertionError(f"the frozen copy of {name}.py is not the D89 blob")
    module = types.ModuleType(f"frozen_d89_{name}")
    module.__file__ = str(_HERE / f"{name}.py.txt")
    sys.modules[module.__name__] = module  # dataclasses look their module up
    exec(compile(data, module.__file__, "exec"), module.__dict__)  # noqa: S102 -- frozen, hash-checked
    _LOADED[name] = module
    return module
