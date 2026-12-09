"""D126 (P132 #2): ``run-evidence.json`` is created in ONE step.

P132 showed that D125b's "the file may exist" mutant (MB-9: ``O_TRUNC`` in
place of ``O_EXCL``) is NOT equivalent: when another hand puts the file into
the retained directory after the authority's check and before its open, the
original refused (with a ``FileExistsError``, not the ``TrustError`` of every
other refusal) and the mutant wrote the authority's values over -- or
through -- the planted file.

The authority now creates the file with ``O_CREAT | O_EXCL`` alone (no
separate check to race with) and refuses an existing one with a
``TrustError``. The other hand is made deterministic here: it acts inside
the authority's ``os.open`` of that one name, right before the real call.

Synthetic data only."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import test_d123_wc3a as d123  # type: ignore[import-not-found]

from support import e6_run_evidence as run_values
from support import e6_trust as trust

NAME = run_values.NAME
OUTSIDE = b'{"kept": "outside"}'


def _other_hand(monkeypatch: pytest.MonkeyPatch, plant: Any) -> list[str]:
    """The planted file appears between whatever the authority checked and
    its creating ``os.open`` of the run values (once)."""
    real = os.open
    done: list[str] = []

    def opened(path: Any, flags: int, *a: Any, **kw: Any) -> int:
        named = isinstance(path, (str, os.PathLike)) and os.path.basename(os.fspath(path)) == NAME
        if named and flags & os.O_CREAT and not done:
            done.append(os.fspath(path))
            plant(Path(os.fspath(path)))
        return real(path, flags, *a, **kw)

    monkeypatch.setattr(os, "open", opened)  # the authority's ``os`` is this module
    return done


@pytest.mark.parametrize("kind", ["plain", "hardlink", "symlink"])
def test_r_1_a_file_put_there_before_the_creation_is_refused_as_a_trust_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """R-1 (new; P132 #2): whatever the other hand put at the name (a plain
    file, a hard link to a file it keeps, a symbolic link), the authority
    makes no bundle, refuses with a ``TrustError`` naming the file (never a
    bare ``FileExistsError``), writes nothing through it and leaves nothing
    retained."""
    outside = tmp_path / "outside-file"
    outside.write_bytes(OUTSIDE)

    def plant(p: Path) -> None:
        if kind == "plain":
            p.write_bytes(b'{"planted": true}')
        elif kind == "hardlink":
            os.link(outside, p)
        else:
            os.symlink(outside, p)

    w = d123.world(tmp_path, monkeypatch, "a", max_retained=8)
    done = _other_hand(monkeypatch, plant)
    with pytest.raises(trust.TrustError, match=f"the replay wrote {NAME}"):
        w.verify()
    assert len(done) == 1  # the scene happened: the authority did reach its creation
    assert outside.read_bytes() == OUTSIDE  # nothing written over or through it
    assert list(w.root.iterdir()) == []


def test_r_2_control_without_the_other_hand_the_bundle_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-2 (held): the same world, the same watch on ``os.open``, nobody
    planting: one creating open of the run values, and a bundle whose
    judgement ends as before."""
    w = d123.world(tmp_path, monkeypatch, "a", max_retained=8)
    done = _other_hand(monkeypatch, lambda p: None)
    bundle = w.verify()
    assert len(done) == 1
    assert (Path(bundle.evidence_dir) / NAME).is_file()


def test_r_3_the_creation_is_one_exclusive_open_with_no_check_before_it() -> None:
    """R-3 (new): in the source of the authority's bundle step the run
    values are opened once, with ``O_CREAT | O_EXCL | O_NOFOLLOW``, and no
    ``lexists`` of that path precedes it (a check there is a window)."""
    import inspect

    src = inspect.getsource(trust)
    at = src.index("values = work / run_values.NAME")
    part = src[at : src.index("os.walk(work)", at)]
    assert part.count("os.open(values,") == 1
    assert "os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW" in part
    assert "lexists" not in part
    assert "except FileExistsError" in part
