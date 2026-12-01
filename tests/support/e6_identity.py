"""D64-03, D66-01: the identity of the code that executes and of the
approval that authorizes it.

TRUST BOUNDARY (D66-01). Nothing the execution subject can write establishes
its own authority -- no environment variable, no file in the checkout, no
commit it can create. The authority is a ``TrustAnchor`` handed over by a
TRUSTED LAUNCHER: a component outside the run's workload, under the owner's
control, which neither P1, P2, DS nor the evaluated code can write. It holds
three values fixed when the owner approves the run:

- V, the approval commit (exact SHA): the checkout MUST be exactly V;
- E, the execution code (exact SHA), an ancestor of V, V != E;
- the canonical RunSpec digest, which V's approval list must contain.

No such launcher exists in this repository: the real E-6 entry point refuses
(``E6_NO_TRUSTED_LAUNCHER``) until one is built and approved with the
environment. The anchors in the tests are synthetic.

Checked here, read-only, with local git and the interpreter's own state:

1. HEAD is exactly the anchor's V (a locally created approval commit is
   rejected), E is an ancestor, V != E, and between them only the approval
   file and documents changed;
2. the approval file is EXACTLY: an optional docstring, an optional
   ``from __future__ import annotations``, and one annotated assignment of a
   ``frozenset`` of 64-hex string literals -- any other statement or
   construct is rejected (it is never executed);
3. the anchor's spec digest is in V's approved set;
4. the closed input inventory: under the code paths, NOTHING that is not a
   tracked, unmodified file of E -- no untracked or ignored file of any
   kind (bytecode caches, archives, ``.pth``, extensions included);
5. every loaded project module: loaded by the source loader (no bytecode-
   only, zip or extension loader), from a tracked path whose CURRENT content
   is the blob of E at that path, with no cached bytecode in use
   (``sys.dont_write_bytecode`` and no ``__pycache__`` present);
6. ``sys.path``: no zip archive and no directory inside the checkout other
   than the approved import roots;
7. later imports: ``ImportGuard`` (a meta-path finder) refuses, and records,
   any project-package import from outside the inventory.

ASSUMPTIONS (not proven here): a trustworthy OS, interpreter and git; files
not changed between their check and their use other than through paths the
guard sees; the launcher's anchor is genuine. Comparing content with E's
blobs at check time does not PROVE what the interpreter executed earlier:
it binds the files on disk to E under those assumptions only.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.machinery
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

APPROVAL_FILE = "tests/support/e6_approved_runs.py"
CODE_PATHS = ("src", "tests", "tools", "pyproject.toml", "uv.lock")
IMPORT_ROOTS = ("src", "tests", "tools")
PROJECT_PACKAGES = ("agent_core", "agent_core_broker", "agent_core_supervisor", "support")
_GIT = ("git", "-c", "core.quotePath=false")
_HEX40 = frozenset("0123456789abcdef")


class IdentityError(Exception):
    pass


@dataclass(frozen=True)
class TrustAnchor:
    """What the trusted launcher hands over (never read from the subject)."""

    approval_commit: str  # V
    execution_sha: str  # E
    spec_digest: str  # the canonical RunSpec digest the owner approved

    def __post_init__(self) -> None:
        for name in ("approval_commit", "execution_sha"):
            value = getattr(self, name)
            if not (isinstance(value, str) and len(value) == 40 and set(value) <= _HEX40):
                raise IdentityError(f"the anchor's {name} is not a full commit id")
        digest: object = self.spec_digest
        if not (isinstance(digest, str) and len(digest) == 64 and set(digest) <= _HEX40):
            raise IdentityError("the anchor's spec digest is not a SHA-256")
        if self.approval_commit == self.execution_sha:
            raise IdentityError("the approval commit V must not be the execution code E")


@dataclass(frozen=True)
class ExecutionIdentity:
    execution_sha: str  # E
    approval_commit: str  # V (the checkout, as the anchor named it)
    approved: frozenset[str]  # the digests V approves
    spec_digest: str  # the anchor's, verified to be among them


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(  # a fixed local git command, no shell
            [*_GIT, "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise IdentityError(f"git {args[0]} failed: {type(exc).__name__}") from exc
    return done.stdout


def _git_bytes(root: Path, *args: str) -> bytes:
    try:
        done = subprocess.run(  # a fixed local git command, no shell
            [*_GIT, "-C", str(root), *args], check=True, capture_output=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise IdentityError(f"git {args[0]} failed: {type(exc).__name__}") from exc
    return done.stdout


def _is_commit(root: Path, sha: str) -> bool:
    try:
        return _git(root, "cat-file", "-t", sha).strip() == "commit"
    except IdentityError:
        return False


def _allowed_between(path: str) -> bool:
    return path == APPROVAL_FILE or path.startswith("docs/") or path.endswith(".md")


def _is_future_annotations(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and node.level == 0
        and [(a.name, a.asname) for a in node.names] == [("annotations", None)]
    )


def _is_docstring(node: ast.stmt, index: int) -> bool:
    return (
        index == 0
        and isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _is_frozenset_str_annotation(node: ast.expr | None) -> bool:
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id == "frozenset"
        and isinstance(node.slice, ast.Name)
        and node.slice.id == "str"
    )


def parse_approved(text: str) -> frozenset[str]:
    """D66-01: the approved digests, read WITHOUT executing the file, from a
    file that is exactly the permitted shape; anything else is rejected."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        raise IdentityError("the approval list does not parse") from exc
    assignment: ast.AnnAssign | None = None
    for index, node in enumerate(tree.body):
        if _is_docstring(node, index) or _is_future_annotations(node):
            continue
        if (
            assignment is None
            and isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "APPROVED_RUN_SPECS"
            and node.simple == 1
            and _is_frozenset_str_annotation(node.annotation)
        ):
            assignment = node
            continue
        raise IdentityError(f"a statement the approval list may not hold (line {node.lineno})")
    if assignment is None or assignment.value is None:
        raise IdentityError("the approval list is not one plain assignment")
    call = assignment.value
    if not (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "frozenset"
        and not call.keywords
        and len(call.args) <= 1
    ):
        raise IdentityError("the approval list is not a frozenset literal")
    if not call.args:
        return frozenset()
    arg = call.args[0]
    if isinstance(arg, ast.Dict) and not arg.keys:
        return frozenset()  # frozenset({}): empty
    if not isinstance(arg, (ast.Set, ast.List, ast.Tuple)):
        raise IdentityError("the approval list is not a literal collection")
    digests = []
    for elt in arg.elts:
        if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
            raise IdentityError("an approved digest is not a string literal")
        value = elt.value
        if len(value) != 64 or not set(value) <= _HEX40:
            raise IdentityError("an approved digest is not a SHA-256")
        digests.append(value)
    if len(set(digests)) != len(digests):
        raise IdentityError("an approved digest is listed twice")
    return frozenset(digests)


def _blob_id(data: bytes) -> str:
    """git's blob id of ``data`` (sha1 over the blob header and content)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def _inventory(root: Path, commit: str) -> dict[Path, str]:
    """The closed input inventory: every file of ``commit`` under the code
    paths, by absolute path, with its blob id."""
    listing = _git(root, "ls-tree", "-r", "--full-tree", commit, "--", *CODE_PATHS)
    found: dict[Path, str] = {}
    for line in listing.splitlines():
        meta, _, name = line.partition("\t")
        mode, kind, blob = meta.split()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise IdentityError(f"{name}: not a regular file in the approved code")
        found[(root / name).resolve()] = blob
    return found


def _module_files(modules: Mapping[str, ModuleType | None]) -> Iterable[tuple[str, ModuleType]]:
    for name, module in list(modules.items()):
        if module is not None and name.split(".", 1)[0] in PROJECT_PACKAGES:
            yield name, module


def check_module(name: str, module: Any, inventory: Mapping[Path, str]) -> None:
    """One loaded project module: the source loader, a file of the inventory,
    its current content E's blob, no bytecode cache in use."""
    file = getattr(module, "__file__", None)
    if file is None:
        raise IdentityError(f"module {name} has no file")
    loader = getattr(module, "__loader__", None)
    if not isinstance(loader, importlib.machinery.SourceFileLoader):
        raise IdentityError(f"module {name} was not loaded from source")
    path = Path(file).resolve()
    blob = inventory.get(path)
    if blob is None:
        raise IdentityError(f"module {name} is not loaded from the approved code")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise IdentityError(f"module {name}: its source cannot be read") from exc
    if _blob_id(data) != blob:
        raise IdentityError(f"module {name}: its source is not E's")
    cached = getattr(module, "__cached__", None)
    if cached is not None and Path(cached).exists():
        raise IdentityError(f"module {name}: a bytecode cache exists for it")


def check_sys_path(root: Path, entries: Sequence[str]) -> None:
    allowed = {(root / r).resolve() for r in IMPORT_ROOTS}
    for entry in entries:
        if entry.endswith((".zip", ".egg", ".whl")):
            raise IdentityError(f"an archive on the import path: {entry}")
        path = Path(entry or ".").resolve()
        inside = path == root or root in path.parents
        if inside and path not in allowed:
            raise IdentityError(f"an unapproved import root inside the checkout: {entry}")


def verify_execution(
    root: Path,
    anchor: TrustAnchor,
    *,
    modules: Mapping[str, ModuleType | None] | None = None,
    path_entries: Sequence[str] | None = None,
    dont_write_bytecode: bool | None = None,
) -> ExecutionIdentity:
    """E, V and the approved spec digest, verified against the TRUSTED anchor
    from the checkout at ``root`` (``IdentityError`` otherwise)."""
    root = root.resolve()
    if not _is_commit(root, anchor.execution_sha):
        raise IdentityError("the execution code E is not a commit of this repository")
    head = _git(root, "rev-parse", "HEAD").strip()
    if head != anchor.approval_commit:
        raise IdentityError("the checkout is not the approval commit the launcher named")
    try:
        _git(root, "merge-base", "--is-ancestor", anchor.execution_sha, head)
    except IdentityError as exc:
        raise IdentityError("the approval commit V does not descend from E") from exc
    changed = [
        p for p in _git(root, "diff", "--name-only", anchor.execution_sha, head).split("\n") if p
    ]
    moved = sorted(p for p in changed if not _allowed_between(p))
    if moved:
        raise IdentityError(f"{len(moved)} path(s) that run changed between E and V")
    approved = parse_approved(_git(root, "show", f"{head}:{APPROVAL_FILE}"))
    if anchor.spec_digest not in approved:
        raise IdentityError("the approval commit does not approve this specification")
    dirty = _git(root, "status", "--porcelain", "--untracked-files=all", "--", *CODE_PATHS)
    if dirty.strip():
        raise IdentityError("modified or untracked files among the code paths")
    ignored = [
        p
        for p in _git(
            root, "ls-files", "--others", "--ignored", "--exclude-standard", "--", *CODE_PATHS
        ).split("\n")
        if p
    ]
    if ignored:
        raise IdentityError(f"{len(ignored)} ignored input(s) among the code paths")
    if (
        sys.dont_write_bytecode if dont_write_bytecode is None else dont_write_bytecode
    ) is not True:
        raise IdentityError("the interpreter may write bytecode caches (run with -B)")
    inventory = _inventory(root, anchor.execution_sha)
    for name, module in _module_files(sys.modules if modules is None else modules):
        check_module(name, module, inventory)
    check_sys_path(root, sys.path if path_entries is None else path_entries)
    return ExecutionIdentity(anchor.execution_sha, head, approved, anchor.spec_digest)


@dataclass
class ImportGuard:
    """A meta-path finder that refuses, and records, any LATER import of a
    project package whose source is not in the inventory or not E's."""

    root: Path
    inventory: Mapping[Path, str]
    refused: list[str] = field(default_factory=list)

    def find_spec(self, name: str, path: Any = None, target: Any = None) -> Any:
        if name.split(".", 1)[0] not in PROJECT_PACKAGES:
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is None:
                continue
            origin = Path(spec.origin).resolve() if spec.origin else None
            ok = (
                origin is not None
                and isinstance(spec.loader, importlib.machinery.SourceFileLoader)
                and self.inventory.get(origin) == _blob_id(origin.read_bytes())
            )
            if not ok:
                self.refused.append(name)
                raise ImportError(f"E6 import guard: {name} is not approved code")
            return spec
        return None

    def install(self) -> None:
        if self not in sys.meta_path:
            sys.meta_path.insert(0, self)

    def remove(self) -> None:
        if self in sys.meta_path:
            sys.meta_path.remove(self)


def guard_for(root: Path, anchor: TrustAnchor) -> ImportGuard:
    root = root.resolve()
    return ImportGuard(root, _inventory(root, anchor.execution_sha))
