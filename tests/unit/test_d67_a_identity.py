"""D67-A (D66-01 trusted approval and execution identity): permanent
regressions of the D66 finding(s) on the shared evidence layer. Each test
that reproduces a D66 counterexample keeps its adversarial condition and
asserts the corrected rejection. Synthetic data only, temporary git
repositories and synthetic trust anchors: no real run, no real approval.
"""

from __future__ import annotations

import importlib.machinery
import subprocess
import sys
import types
from pathlib import Path

import pytest

from support import e6_identity

DIGEST = "ab" * 32


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def _repo(
    tmp_path: Path, *, approval: str | None = None, ignore: str = ""
) -> tuple[Path, str, str]:
    """E (code), then V (only the approval list and a document)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    if ignore:
        (repo / ".gitignore").write_text(ignore)
    (repo / "src" / "agent_core").mkdir(parents=True)
    (repo / "tests" / "support").mkdir(parents=True)
    (repo / "src" / "agent_core" / "__init__.py").write_text("")
    (repo / "src" / "agent_core" / "code.py").write_text("X = 1\n")
    approval_path = repo / e6_identity.APPROVAL_FILE
    approval_path.write_text("APPROVED_RUN_SPECS: frozenset[str] = frozenset()\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "E")
    e_sha = _git(repo, "rev-parse", "HEAD")
    approval_path.write_text(
        approval
        if approval is not None
        else f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n'
    )
    (repo / "docs").mkdir()
    (repo / "docs" / "approval.md").write_text("approved\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "V")
    return repo, e_sha, _git(repo, "rev-parse", "HEAD")


def _anchor(v_sha: str, e_sha: str, digest: str = DIGEST) -> e6_identity.TrustAnchor:
    return e6_identity.TrustAnchor(approval_commit=v_sha, execution_sha=e_sha, spec_digest=digest)


def _module(name: str, file: Path) -> types.ModuleType:
    module = types.ModuleType(name)
    module.__file__ = str(file)
    module.__loader__ = importlib.machinery.SourceFileLoader(name, str(file))
    return module


def _verify(repo: Path, anchor: e6_identity.TrustAnchor, **kw: object) -> object:
    args: dict[str, object] = {"modules": {}, "path_entries": [], "dont_write_bytecode": True}
    args.update(kw)
    return e6_identity.verify_execution(repo, anchor, **args)  # type: ignore[arg-type]


# ---------------------------------------------------------------- D66-01 trusted identity


def test_d66_01_the_trusted_anchor_verifies_e_v_and_digest(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    found = _verify(repo, _anchor(v_sha, e_sha))
    assert isinstance(found, e6_identity.ExecutionIdentity)
    assert (found.execution_sha, found.approval_commit, found.spec_digest) == (
        e_sha,
        v_sha,
        DIGEST,
    )


def test_d66_01_a_self_made_approval_commit_is_rejected(tmp_path: Path) -> None:
    """The D66 counterexample: the subject commits its own approval on top of
    the owner's V. HEAD is no longer the anchor's V: rejected."""
    repo, e_sha, v_sha = _repo(
        tmp_path, approval="APPROVED_RUN_SPECS: frozenset[str] = frozenset()\n"
    )
    other = "cd" * 32
    (repo / e6_identity.APPROVAL_FILE).write_text(
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{other}"}})\n'
    )
    _git(repo, "commit", "-q", "-am", "self-approval")
    forged = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(e6_identity.IdentityError, match="not the approval commit"):
        _verify(repo, _anchor(v_sha, e_sha, other))
    # Even naming the forged commit, the anchor must come from the launcher:
    # a subject that could hand over its own anchor is outside the boundary,
    # and the owner's V does not approve the forged digest.
    _git(repo, "checkout", "-q", v_sha)
    with pytest.raises(e6_identity.IdentityError, match="does not approve"):
        _verify(repo, _anchor(v_sha, e_sha, other))
    del forged


def test_d66_01_the_digest_must_be_approved_by_v(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    with pytest.raises(e6_identity.IdentityError, match="does not approve"):
        _verify(repo, _anchor(v_sha, e_sha, "ef" * 32))


@pytest.mark.parametrize(
    ("v", "e", "digest"),
    [
        ("short", "a" * 40, DIGEST),
        ("a" * 40, "A" * 40, DIGEST),
        ("a" * 40, "b" * 40, "xyz"),
        ("a" * 40, "a" * 40, DIGEST),
    ],
)
def test_d66_01_a_malformed_anchor_is_refused(v: str, e: str, digest: str) -> None:
    with pytest.raises(e6_identity.IdentityError):
        e6_identity.TrustAnchor(approval_commit=v, execution_sha=e, spec_digest=digest)


def test_d66_01_no_environment_variable_or_file_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    monkeypatch.setenv("AGENTCORE_E6_EXECUTION_SHA", "f" * 40)
    monkeypatch.setenv("AGENTCORE_E6_APPROVAL_COMMIT", "f" * 40)
    (repo / "anchor.json").write_text("{}")  # outside the code paths, never read
    found = _verify(repo, _anchor(v_sha, e_sha))
    assert isinstance(found, e6_identity.ExecutionIdentity)
    assert found.execution_sha == e_sha


@pytest.mark.parametrize("name", ["src/agent_core/__pycache__/code.cpython-312.pyc", "src/lib.zip"])
def test_d66_01_ignored_bytecode_and_archives_are_refused(tmp_path: Path, name: str) -> None:
    """The D66 counterexample: ignored ``.pyc`` and ``.zip`` inputs passed
    because only some suffixes were checked. Any ignored file is refused."""
    repo, e_sha, v_sha = _repo(tmp_path, ignore="__pycache__/\n*.zip\n")
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00planted")
    with pytest.raises(e6_identity.IdentityError, match="ignored input"):
        _verify(repo, _anchor(v_sha, e_sha))


def test_d66_01_the_interpreter_must_not_write_bytecode(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    with pytest.raises(e6_identity.IdentityError, match="bytecode"):
        _verify(repo, _anchor(v_sha, e_sha), dont_write_bytecode=False)


def test_d66_01_path_membership_alone_is_not_integrity(tmp_path: Path) -> None:
    """The D66 counterexample: a module whose ``__file__`` names a tracked
    path passed. The loader, and the content against E's blob, decide."""
    repo, e_sha, v_sha = _repo(tmp_path)
    code = repo / "src" / "agent_core" / "code.py"
    by_path = types.ModuleType("agent_core.code")
    by_path.__file__ = str(code)  # no source loader
    with pytest.raises(e6_identity.IdentityError, match="not loaded from source"):
        _verify(repo, _anchor(v_sha, e_sha), modules={"agent_core.code": by_path})
    zipped = types.ModuleType("agent_core.code")
    zipped.__file__ = str(code)
    zipped.__loader__ = object()  # type: ignore[assignment]
    with pytest.raises(e6_identity.IdentityError, match="not loaded from source"):
        _verify(repo, _anchor(v_sha, e_sha), modules={"agent_core.code": zipped})
    good = _module("agent_core.code", code)
    _verify(repo, _anchor(v_sha, e_sha), modules={"agent_core.code": good})


def test_d66_01_content_must_be_es_blob(tmp_path: Path) -> None:
    """A tracked file whose content differs from E (here assumed-unchanged,
    so status is clean) is not E's code."""
    repo, e_sha, v_sha = _repo(tmp_path)
    code = repo / "src" / "agent_core" / "code.py"
    _git(repo, "update-index", "--assume-unchanged", "src/agent_core/code.py")
    code.write_text("X = 666\n")
    with pytest.raises(e6_identity.IdentityError, match="not E's"):
        _verify(
            repo,
            _anchor(v_sha, e_sha),
            modules={"agent_core.code": _module("agent_core.code", code)},
        )


def test_d66_01_an_existing_bytecode_cache_is_refused(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    code = repo / "src" / "agent_core" / "code.py"
    module = _module("agent_core.code", code)
    cached = tmp_path / "code.cpython.pyc"
    cached.write_bytes(b"")
    module.__cached__ = str(cached)  # type: ignore[attr-defined]
    with pytest.raises(e6_identity.IdentityError, match="bytecode cache"):
        _verify(repo, _anchor(v_sha, e_sha), modules={"agent_core.code": module})


@pytest.mark.parametrize("entry", ["src/lib.zip", "docs", "/elsewhere/x.whl", "."])
def test_d66_01_unexpected_import_paths_are_refused(tmp_path: Path, entry: str) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    path = entry if entry.startswith("/") else str(repo / entry)
    with pytest.raises(e6_identity.IdentityError):
        _verify(repo, _anchor(v_sha, e_sha), path_entries=[path])


def test_d66_01_approved_import_roots_and_outside_paths_pass(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    entries = [str(repo / "src"), str(repo / "tests"), str(tmp_path / "site-packages")]
    _verify(repo, _anchor(v_sha, e_sha), path_entries=entries)


def test_d66_01_the_import_guard_refuses_later_non_inventory_imports(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    planted_root = tmp_path / "planted"
    (planted_root / "agent_core_broker").mkdir(parents=True)
    (planted_root / "agent_core_broker" / "__init__.py").write_text("")
    (planted_root / "agent_core_broker" / "evil_d66.py").write_text("X = 1\n")
    guard = e6_identity.guard_for(repo, _anchor(v_sha, e_sha))
    sys.path.insert(0, str(planted_root))
    saved = {k: v for k, v in sys.modules.items() if k.startswith("agent_core_broker")}
    for key in saved:
        del sys.modules[key]
    guard.install()
    try:
        with pytest.raises(ImportError, match="import guard"):
            __import__("agent_core_broker.evil_d66")
    finally:
        guard.remove()
        sys.path.remove(str(planted_root))
        for key in [k for k in sys.modules if k.startswith("agent_core_broker")]:
            del sys.modules[key]
        sys.modules.update(saved)
    assert guard.refused
    assert guard not in sys.meta_path


def test_d66_01_the_import_guard_admits_es_code(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path)
    guard = e6_identity.guard_for(repo, _anchor(v_sha, e_sha))
    saved = {
        k: v for k, v in sys.modules.items() if k == "agent_core" or k.startswith("agent_core.")
    }
    for key in saved:
        del sys.modules[key]
    sys.path.insert(0, str(repo / "src"))
    guard.install()
    try:
        module = __import__("agent_core.code", fromlist=["X"])
        assert module.X == 1
    finally:
        guard.remove()
        sys.path.remove(str(repo / "src"))
        for key in [k for k in sys.modules if k == "agent_core" or k.startswith("agent_core.")]:
            del sys.modules[key]
        sys.modules.update(saved)
    assert guard.refused == []


@pytest.mark.parametrize(
    "text",
    [
        # the D66 counterexample: extra statements around the literal
        f'import os\nAPPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n',
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\nos.system("x")\n',
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n'
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n',
        f'def f():\n    pass\nAPPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n',
        '"""doc"""\n"""second string"""\n'
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n',
        f'APPROVED_RUN_SPECS: set[str] = frozenset({{"{DIGEST}"}})\n',
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}}, key=1)\n',
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}", "{DIGEST}"}})\n',
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST.upper()}"}})\n',
        "from __future__ import division\nAPPROVED_RUN_SPECS: frozenset[str] = frozenset()\n",
        "",
    ],
)
def test_d66_01_the_whole_approval_ast_is_validated(text: str) -> None:
    with pytest.raises(e6_identity.IdentityError):
        e6_identity.parse_approved(text)


def test_d66_01_the_permitted_approval_shape_parses() -> None:
    text = (
        '"""doc"""\n\nfrom __future__ import annotations\n\n'
        f'APPROVED_RUN_SPECS: frozenset[str] = frozenset({{"{DIGEST}"}})\n'
    )
    assert e6_identity.parse_approved(text) == frozenset({DIGEST})
    assert (
        e6_identity.parse_approved("APPROVED_RUN_SPECS: frozenset[str] = frozenset()\n")
        == frozenset()
    )


def test_d66_01_the_repository_approves_nothing_and_parses_strictly() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / e6_identity.APPROVAL_FILE).read_text()
    assert e6_identity.parse_approved(text) == frozenset()
