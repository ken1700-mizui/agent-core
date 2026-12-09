"""D125b (the D125b instruction, work 5): the structural criterion with the
material file.

The use stage performs no operation on the evidence files, the new
``run-evidence.json`` included, in every form: (a), (a1), (b) over the
stand-in replay (``e6_formal_world``) and, where the real replay's world
exists (B), (c) and (d). For each form:

- ``run-evidence.json`` is one of the retained files;
- the whole formal acceptance opens it by a name relative to the held
  descriptor exactly twice (stage 5, the read and digest; stage 12, the
  re-check), and every operation on it is relative to the held descriptor
  and the same as on the record (C6 treats it as every retained file);
- the use stage has no evidence-file operation at all (S-1), the new file
  included;
- the use decodes the run values from the lease's bytes: the bytes given to
  the decoder are the retained file's bytes (read here before the trace).

Synthetic only: temporary directories and fakes.
"""

from __future__ import annotations

import importlib
import importlib.util
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_run_evidence as run_values
from support import e6_use_trace as tr
from support.e6_launcher import RECORD_NAME

NAME = run_values.NAME
REAL = importlib.util.find_spec("support.e6_real_world") is not None
FORMS = ("a", "a1", "b", *(("c", "d") if REAL else ()))
SYNTHETIC = ("synthetic provenance never qualifies",)


def _world(tmp: Path, mp: pytest.MonkeyPatch, form: str) -> Any:
    if form in ("c", "d"):
        rw: Any = importlib.import_module("support.e6_real_world")
        return rw.make_real_world(tmp, form=form)
    d123: Any = importlib.import_module("test_d123_wc3a")
    return d123.world(tmp, mp, form)


@pytest.mark.parametrize("form", FORMS)
def test_t_1_the_material_file_is_never_touched_by_the_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    w = _world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    assert NAME in dict(bundle.retained)
    on_disk = Path(bundle.evidence_dir, NAME).read_bytes()
    decoded: list[bytes] = []
    real = run_values.decode

    def decode(data: bytes, **kw: Any) -> Any:
        decoded.append(bytes(data))
        return real(data, **kw)

    monkeypatch.setattr(run_values, "decode", decode)
    trace = tr.install(monkeypatch)
    v = w.formal(bundle)
    tr.stop()
    assert (v.result, tuple(v.reasons)) == (e6.UNCONFIRMED, SYNTHETIC)
    assert trace.entered("use") == 1, "the use stage was not traced"
    assert trace.evidence("use") == [], trace.counted("use")
    ops = trace.evidence("formal")
    per: dict[str, Counter[tuple[str, str]]] = {}
    for e, t in ops:
        per.setdefault(Path(str(t)).name, Counter())[(e, tr.kind(t))] += 1
    mine = per[NAME]
    assert mine[("open", "descriptor-relative")] == 2, mine
    # the closed side treats the new file as it treats the record: the same
    # descriptor-relative operations (stages 5-7 and 12), nothing else
    assert mine == per[RECORD_NAME], (mine, per[RECORD_NAME])
    assert {kind for _, kind in mine} == {"descriptor-relative"}, mine
    assert decoded == [on_disk]
