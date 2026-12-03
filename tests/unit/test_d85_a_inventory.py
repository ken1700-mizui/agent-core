"""D85-A: the retained inventory covers DIRECTORY entries (D84 LOW, shared).

Before: ``_contents`` listed only regular files, so an unexpected EMPTY
directory added to the retained evidence after retention -- or a retained
empty directory removed -- left the inventory unchanged and was accepted.
Now every entry below the retained root is inventoried with its type: a
regular file by its content digest, a directory by the ``DIRECTORY``
marker. Legitimate nested evidence is inventoried at retention and
accepted; any addition, removal or type change of an entry is a changed
inventory. Symbolic links and special files are still refused, and the
entry bound still counts every entry (files and directories).

Every case that could block runs under the D83 hard alarm.
"""

from __future__ import annotations

import importlib
import os
import shutil
import stat
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_trust as trust

_d83: Any = importlib.import_module("test_d83_a_shared")
stub_replay = _d83.stub_replay
authority = _d83.authority
verifying_replay = _d83.verifying_replay
bounded = _d83.bounded
_fds = _d83._fds
_formal = _d83._formal
_verify = _d83._verify
_replay_adding = _d83._replay_adding

SYNTHETIC = ("synthetic provenance never qualifies",)
CHANGED = ("the retained evidence: its content is not the verified content",)


def _nested(work: Path) -> None:
    """A legitimate nested evidence structure, made by the replay."""
    (work / "nested" / "deeper").mkdir(parents=True, mode=0o700)
    (work / "nested" / "empty").mkdir(mode=0o700)
    (work / "nested" / "deeper" / "item.txt").write_bytes(b"nested synthetic evidence\n")


@pytest.fixture
def nested(verifying_replay: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    _replay_adding(monkeypatch, _nested)
    out: dict[str, Any] = verifying_replay
    return out


def test_d85_a_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-A euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d85_a_directories_are_inventoried_with_their_type(nested: Any) -> None:
    bundle = _verify(nested)
    retained = dict(bundle.retained)
    for name in ("nested", "nested/deeper", "nested/empty"):
        assert retained[name] == trust.DIRECTORY, name
    assert len(retained["nested/deeper/item.txt"]) == 64  # a regular file: its digest
    assert retained["nested/deeper/item.txt"] != trust.DIRECTORY


def test_d85_a_a_valid_nested_structure_is_accepted(nested: Any) -> None:
    bundle = _verify(nested)
    for _ in range(2):
        with bounded():
            verdict = _formal(nested, bundle)
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


@pytest.mark.parametrize("where", ["top", "nested", "inside-empty"])
def test_d85_a_an_unexpected_empty_directory_is_rejected(nested: Any, where: str) -> None:
    bundle = _verify(nested)
    work = Path(bundle.evidence_dir)
    target = {
        "top": work / "unexpected",
        "nested": work / "nested" / "unexpected",
        "inside-empty": work / "nested" / "empty" / "unexpected",
    }[where]
    target.mkdir(mode=0o700)
    with bounded():
        verdict = _formal(nested, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, CHANGED)


def test_d85_a_a_missing_retained_directory_is_rejected(nested: Any) -> None:
    bundle = _verify(nested)
    os.rmdir(Path(bundle.evidence_dir, "nested", "empty"))
    with bounded():
        verdict = _formal(nested, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, CHANGED)


@pytest.mark.parametrize("change", ["directory-to-file", "file-to-directory"])
def test_d85_a_a_changed_entry_type_is_rejected(nested: Any, change: str) -> None:
    bundle = _verify(nested)
    work = Path(bundle.evidence_dir)
    if change == "directory-to-file":
        os.rmdir(work / "nested" / "empty")
        (work / "nested" / "empty").touch(mode=0o400)
    else:
        item = work / "nested" / "deeper" / "item.txt"
        os.remove(item)
        item.mkdir(mode=0o700)
    with bounded():
        verdict = _formal(nested, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, CHANGED)


def test_d85_a_a_directory_symlink_is_still_refused(nested: Any) -> None:
    bundle = _verify(nested)
    work = Path(bundle.evidence_dir)
    shutil.rmtree(work / "nested" / "empty")
    (work / "nested" / "empty").symlink_to(work / "nested" / "deeper")
    with bounded():
        verdict = _formal(nested, bundle)
    assert verdict.result == e6.FAIL
    assert "symbolic link" in verdict.reasons[0]


def test_d85_a_a_fifo_in_a_nested_directory_is_still_refused(nested: Any) -> None:
    bundle = _verify(nested)
    os.mkfifo(Path(bundle.evidence_dir, "nested", "empty", "pipe"), 0o600)
    with bounded():
        verdict = _formal(nested, bundle)
    assert verdict.result == e6.FAIL
    assert "not a regular file" in verdict.reasons[0]


def test_d85_a_a_socket_in_a_nested_directory_is_still_refused(nested: Any) -> None:
    """D84 confirmed the bounded rejection of a socket entry; the D85 walk
    keeps it. The socket inode is made with ``mknod`` (no network access in
    these tests, and no socket path length limit)."""
    bundle = _verify(nested)
    os.mknod(Path(bundle.evidence_dir, "nested", "empty", "sock"), stat.S_IFSOCK | 0o600)
    with bounded():
        verdict = _formal(nested, bundle)
    assert verdict.result == e6.FAIL
    assert "not a regular file" in verdict.reasons[0]


def test_d85_a_directories_count_toward_the_entry_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for i in range(3):
        (tmp_path / f"d{i}").mkdir()
    (tmp_path / "f").write_bytes(b"")
    monkeypatch.setattr(trust, "MAX_RETAINED_ENTRIES", 3)
    with bounded(), pytest.raises(trust.TrustError, match="more than"):
        trust._contents(tmp_path)
    monkeypatch.setattr(trust, "MAX_RETAINED_ENTRIES", 4)
    with bounded():
        assert len(trust._contents(tmp_path)) == 4


def test_d85_a_a_directory_added_at_retention_is_inventoried_and_cleaned(
    authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resource cleanup is unchanged: an empty directory made by the replay
    is part of the retained evidence and goes with the bundle."""
    a = authority
    _replay_adding(monkeypatch, lambda work: (work / "made-empty").mkdir(mode=0o700))
    before = _fds()
    bundle = _verify(a)
    assert dict(bundle.retained)["made-empty"] == trust.DIRECTORY
    assert a["launcher"].release(bundle) is True
    assert _fds() == before
    assert list(a["root"].iterdir()) == []


def test_d85_a_a_directory_that_cannot_be_listed_is_never_skipped(nested: Any) -> None:
    """A nested directory made unreadable is refused, not silently skipped
    (``os.walk`` ignores such errors by default). UID 0 bypasses directory
    permissions and still lists it: the verified inventory is then intact."""
    bundle = _verify(nested)
    deeper = Path(bundle.evidence_dir, "nested", "deeper")
    os.chmod(deeper, 0)
    try:
        with bounded():
            verdict = _formal(nested, bundle)
    finally:
        os.chmod(deeper, 0o700)
    if os.geteuid() == 0:
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    else:
        assert verdict.result == e6.FAIL
        assert "Permission denied" in verdict.reasons[0]  # refused, with the error
