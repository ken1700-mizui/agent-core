"""G10 B (pre-3a): G06g-add1, the owner of the mark folder's real parent.

docs/reviews/G10_P131_FIXES.md. The folder that really holds P1's mark folder must
belong to P1's own uid or to root, sticky (1777) or not (0755): its owner can rename
P1's folder away and put an older one in its place (Q15 2-3, 2-4). Before G10 the
owner was asked only of a sticky parent. A path with ``..`` and a relative path were
closed in G06g (Q15 2-2); their scenes are repeated here with the owner.

Synthetic data only.
"""

from __future__ import annotations

import os
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import spend_checkpoint_file as scf
from agent_core.adapters.spend_checkpoint_file import CheckpointFileError, SpendCheckpointFile

P1_UID = 4242  # a P1 that is not root, so P1 and root differ under both UIDs
OTHER = 1001  # Q15's other uid (a number only)
MODES = [0o1777, 0o1755, 0o755, 0o700, 0o555]


def _reason(fn: Any) -> str:
    with pytest.raises(CheckpointFileError) as exc:
        fn()
    return exc.value.reason


def _mode(path: Path, mode: int) -> None:
    os.chmod(path, mode)


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    parent = tmp_path / "parent"
    parent.mkdir()
    d = parent / "p1"
    d.mkdir(mode=0o700)
    _mode(d, 0o700)
    return parent, d


class _Os:
    """The adapter's ``os``: the real one, but for the names given."""

    def __init__(self, **names: object) -> None:
        self._names = names

    def __getattr__(self, name: str) -> object:
        if name in self._names:
            return self._names[name]
        return getattr(os, name)


def _with_uid(info: os.stat_result, uid: int) -> os.stat_result:
    fields = list(info[:10])
    fields[4] = uid  # st_uid
    return os.stat_result(fields)


def _as_p1(monkeypatch: pytest.MonkeyPatch, parent: Path, owner: int, p1: int) -> None:
    """P1 runs as ``p1`` and owns its folder and file; ``parent`` is ``owner``'s."""
    real = os.stat(parent)

    def fake_stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        info = os.stat(path, *args, **kwargs)
        if (info.st_dev, info.st_ino) == (real.st_dev, real.st_ino):
            return _with_uid(info, owner)
        return info

    def fstat(fd: int) -> os.stat_result:
        return _with_uid(os.fstat(fd), p1)

    monkeypatch.setattr(scf, "os", _Os(stat=fake_stat, fstat=fstat, geteuid=lambda: p1))


# ---------------------------------------------------------------- Q15 2-4 (new) and 2-3


@pytest.mark.parametrize("mode", MODES)
def test_q15_2_4_a_parent_of_another_uid_is_refused_sticky_or_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int
) -> None:
    parent, d = _tree(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    _mode(parent, mode)
    _as_p1(monkeypatch, parent, OTHER, P1_UID)
    try:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"
        assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"
    finally:
        monkeypatch.undo()
        _mode(parent, 0o700)
    assert f.load() == b"one"  # the refused save wrote nothing


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("owner", [P1_UID, 0])
def test_a_parent_of_p1_or_root_is_taken_sticky_or_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int, owner: int
) -> None:
    parent, d = _tree(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    _mode(parent, mode)
    _as_p1(monkeypatch, parent, owner, P1_UID)
    try:
        assert f.load() == b"one"
    finally:
        monkeypatch.undo()
        _mode(parent, 0o700)


@pytest.mark.parametrize("mode", [0o777, 0o775, 0o757])
@pytest.mark.parametrize("owner", [P1_UID, 0, OTHER])
def test_a_parent_others_may_write_in_is_refused_whoever_owns_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int, owner: int
) -> None:
    """The mode check of G06f stays beside the owner check."""
    parent, d = _tree(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    _mode(parent, mode)
    _as_p1(monkeypatch, parent, owner, P1_UID)
    try:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    finally:
        monkeypatch.undo()
        _mode(parent, 0o700)


def test_root_is_not_p1_when_p1_is_another_uid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A parent of uid 0 is taken because root is trusted, not because it is P1."""
    parent, d = _tree(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    _mode(parent, 0o755)
    _as_p1(monkeypatch, parent, P1_UID, 0)  # P1 is root; the parent is uid 4242's
    try:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    finally:
        monkeypatch.undo()
        _mode(parent, 0o700)


# ---------------------------------------------------------------- Q15's scenes, with a real chown


@pytest.mark.parametrize("mode", [0o755, 0o1777])
def test_q15_the_other_uid_owns_the_parent_really(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int
) -> None:
    """Q15 2-3 and 2-4 as Q15 ran them: the parent is uid 1001's, P1 is the caller.
    Run as root the parent is really chowned; otherwise (no chown) its owner is faked."""
    parent, d = _tree(tmp_path)
    f = SpendCheckpointFile(d / "mark.json")
    f.save(b"one")
    me = os.geteuid()
    if me == 0:
        os.chown(parent, OTHER, OTHER)
    else:
        _as_p1(monkeypatch, parent, OTHER, me)
    _mode(parent, mode)
    try:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"
        assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"
    finally:
        monkeypatch.undo()
        if me == 0:
            os.chown(parent, 0, 0)
        _mode(parent, 0o700)
    assert f.load() == b"one"


# ---------------------------------------------------------------- Q15 2-2 with the owner


def test_q15_2_2_a_relative_path_is_checked_against_the_real_parents_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent, d = _tree(tmp_path)
    SpendCheckpointFile(d / "mark.json").save(b"one")
    _mode(parent, 0o755)
    monkeypatch.chdir(d)
    f = SpendCheckpointFile(Path("mark.json"))
    assert f.load() == b"one"
    _as_p1(monkeypatch, parent, OTHER, P1_UID)
    assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"


def test_q15_2_2_a_symlinked_way_is_checked_against_the_real_parents_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lexical parent (``closed/link``) is not what is asked: the real one is."""
    parent, d = _tree(tmp_path)
    SpendCheckpointFile(d / "mark.json").save(b"one")
    _mode(parent, 0o755)
    closed = tmp_path / "closed"
    closed.mkdir(mode=0o700)
    (closed / "link").symlink_to(parent)
    f = SpendCheckpointFile(closed / "link" / "p1" / "mark.json")
    assert f.load() == b"one"
    _as_p1(monkeypatch, parent, OTHER, P1_UID)
    assert _reason(f.load) == "PARENT_NOT_PRIVATE"


@pytest.mark.parametrize("where", ["sub/../mark.json", "../p1/mark.json", "sub/../../p1/mark.json"])
def test_q15_2_2_a_path_with_dot_dot_is_refused_before_anything_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    _, d = _tree(tmp_path)
    (d / "sub").mkdir(mode=0o700)
    SpendCheckpointFile(d / "mark.json").save(b"one")
    opened: list[object] = []

    def spy_open(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(path)
        return os.open(path, *args, **kwargs)

    monkeypatch.setattr(scf, "os", _Os(open=spy_open))
    f = SpendCheckpointFile(d / where)
    assert _reason(f.load) == "BAD_PATH"
    assert _reason(partial(f.save, b"two")) == "BAD_PATH"
    assert opened == []
    monkeypatch.undo()
    assert SpendCheckpointFile(d / "mark.json").load() == b"one"
