"""Weekend W5 (provisional): the evidence export manifest, on temporary
directories only. Nothing is uploaded."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from support import e6_export as ex

META: dict[str, Any] = {
    "run_id": "run-1",
    "spec_digest": "a" * 64,
    "execution_sha": "b" * 40,
    "collection_id": "col-1",
}


def _export(tmp_path: Path) -> Path:
    root = tmp_path / "export"
    (root / "record").mkdir(parents=True)
    (root / "record" / "deadline-supervisor.log").write_text('{"seq": 0}\n')
    (root / "trace-w1.txt").write_text("# tracer: nop\n")
    return root


FILES = ["record/deadline-supervisor.log", "trace-w1.txt"]


def test_a_manifest_binds_every_file_to_its_run(tmp_path: Path) -> None:
    root = _export(tmp_path)
    manifest = ex.build_manifest(root, FILES, **META)
    assert [e["path"] for e in manifest["files"]] == sorted(FILES)
    assert manifest["run_id"] == "run-1"
    assert len(manifest["manifest_sha256"]) == 64
    assert ex.verify_manifest(root, manifest) == []


@pytest.mark.parametrize("name", ["/etc/passwd", "../outside.txt", "record/../trace-w1.txt", ""])
def test_paths_must_stay_inside(tmp_path: Path, name: str) -> None:
    root = _export(tmp_path)
    with pytest.raises(ex.ExportError):
        ex.build_manifest(root, [name], **META)


def test_links_and_non_files_are_refused(tmp_path: Path) -> None:
    root = _export(tmp_path)
    (root / "link.txt").symlink_to(root / "trace-w1.txt")
    with pytest.raises(ex.ExportError, match="not a regular file"):
        ex.build_manifest(root, ["link.txt"], **META)
    with pytest.raises(ex.ExportError):
        ex.build_manifest(root, ["record"], **META)


@pytest.mark.parametrize("name", ["ds.key", "ds_key.hex", "api-token.txt", ".env"])
def test_key_files_are_never_exported(tmp_path: Path, name: str) -> None:
    root = _export(tmp_path)
    (root / name).write_text("00\n")
    with pytest.raises(ex.ExportError):
        ex.build_manifest(root, [name], **META)


def test_content_with_a_secret_is_refused(tmp_path: Path) -> None:
    root = _export(tmp_path)
    marker = "-----BEGIN " + "PRIVATE KEY-----"  # built here: not stored in the repository
    (root / "notes.txt").write_text(f"{marker}\n")
    with pytest.raises(ex.ExportError, match="secret scan"):
        ex.build_manifest(root, ["notes.txt"], **META)


def test_size_bound_and_incomplete_metadata(tmp_path: Path) -> None:
    root = _export(tmp_path)
    with pytest.raises(ex.ExportError, match="larger"):
        ex.build_manifest(root, FILES, max_bytes=4, **META)
    with pytest.raises(ex.ExportError):
        ex.build_manifest(root, FILES, **{**META, "collection_id": ""})
    with pytest.raises(ex.ExportError):
        ex.build_manifest(root, [*FILES, FILES[0]], **META)


def test_verification_finds_changes_extras_and_a_forged_manifest(tmp_path: Path) -> None:
    root = _export(tmp_path)
    manifest = ex.build_manifest(root, FILES, **META)
    (root / "trace-w1.txt").write_text("# changed\n")
    assert any("differs" in p for p in ex.verify_manifest(root, manifest))
    root2 = _export(tmp_path / "b")
    manifest2 = ex.build_manifest(root2, FILES, **META)
    (root2 / "extra.txt").write_text("x\n")
    assert any("outside the manifest" in p for p in ex.verify_manifest(root2, manifest2))
    assert ex.verify_manifest(root2, manifest2, exact=False) == []
    forged = {**manifest2, "run_id": "run-other"}
    assert any("own digest" in p for p in ex.verify_manifest(root2, forged, exact=False))
