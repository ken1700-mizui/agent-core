"""D83 related-path inspection (target A first; cherry-picked to B).

- D83-R1 (found while inspecting the paths next to D82-02): the granted
  RunSpec input is read by ``read_verified``, which opened it for reading
  without ``O_NONBLOCK`` and read it to EOF without a bound. A FIFO in its
  place blocked ``verify_run`` indefinitely before anything was retained.
  It is now opened without blocking (a special file is refused by the
  opened descriptor) and read within ``MAX_GRANTED_INPUT`` bytes.
- A FIFO in the place of the verification lock at retention was already
  refused without blocking (``_prepare_lock`` opens with ``O_NONBLOCK``);
  covered here so the property stays.

Every potentially blocking case runs under the D83 hard alarm.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from support import e6_trust as trust

_d83: Any = importlib.import_module("test_d83_a_shared")
stub_replay = _d83.stub_replay
authority = _d83.authority
bounded = _d83.bounded
_fds = _d83._fds
_verify = _d83._verify


def _fifo_input(tmp: Path) -> Path:
    root = tmp / "fifo-inputs"
    root.mkdir()
    os.mkfifo(root / trust.RUNSPEC_INPUT, 0o600)
    return root


def test_d83_r1_a_fifo_input_is_refused_without_blocking(authority: Any, tmp_path: Path) -> None:
    a = authority
    root = _fifo_input(tmp_path)
    before = _fds()
    with bounded(), pytest.raises(trust.TrustError, match="not a regular file"):
        trust.read_verified(root, trust.RUNSPEC_INPUT, a["grant"])
    assert _fds() == before


def test_d83_r1_verify_run_with_a_fifo_input_is_refused_without_blocking(
    authority: Any, tmp_path: Path
) -> None:
    a = authority
    root = _fifo_input(tmp_path)
    with bounded(), pytest.raises(trust.TrustError, match="not a regular file"):
        a["launcher"].verify_run(a["grant"], run_id=a["spec"].run_id, input_root=root,
                                 export_dir=a["export"])  # fmt: skip
    assert list(a["root"].iterdir()) == []


def test_d83_r1_the_granted_input_is_read_within_a_bound(
    authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = authority
    size = (a["inputs"] / trust.RUNSPEC_INPUT).stat().st_size
    monkeypatch.setattr(trust, "MAX_GRANTED_INPUT", size - 1)
    with bounded(), pytest.raises(trust.TrustError, match="larger than its bound"):
        trust.read_verified(a["inputs"], trust.RUNSPEC_INPUT, a["grant"])
    monkeypatch.setattr(trust, "MAX_GRANTED_INPUT", size)
    with bounded():
        assert trust.read_verified(a["inputs"], trust.RUNSPEC_INPUT, a["grant"])


def test_d83_a_fifo_lock_at_retention_is_refused_without_blocking(
    authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = authority
    module = sys.modules["d76_stub_replay"]
    copy: Callable[..., Any] = module.replay_export

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        out = copy(directory, workdir=workdir, **kw)
        os.mkfifo(workdir / "deadline-supervisor.log.lock", 0o600)
        return out

    monkeypatch.setattr(module, "replay_export", replay_export)
    before = _fds()
    with bounded(), pytest.raises(trust.TrustError, match="lock is not a regular file"):
        _verify(a)
    assert list(a["root"].iterdir()) == []
    assert _fds() == before
    assert a["launcher"].ledger._locks == {}
