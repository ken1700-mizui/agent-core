"""D64-03: the identity of the code that actually executes, and of the
approval that authorizes it -- established from the repository itself,
never from an environment variable or a caller's claim.

Two commits, never one (no commit can contain its own SHA):

- E, the execution code: frozen first and named in the run specification
  (``execution_sha``);
- V, the approval: a later commit, a descendant of E, that changes nothing
  that runs -- only the approved-digest list (``APPROVAL_FILE``) and
  documents. The owner approves the specification's digest by authorizing
  V (recorded in OWNER_DECISIONS); this module checks that the checkout IS
  V and that the code in it IS E's.

Checked, read-only, with local git: HEAD is V and differs from E; E is an
ancestor of V; between them only the approval file and documents changed;
no tracked code path is modified and no untracked or ignored executable
input sits among them; every loaded project module is a tracked file of the
checkout. Not checked (out of scope, no new infrastructure): a compromised
git binary or interpreter, or a signature on V -- V's authority is the
owner's record of it.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

APPROVAL_FILE = "tests/support/e6_approved_runs.py"
CODE_PATHS = ("src", "tests", "tools", "pyproject.toml", "uv.lock")
PROJECT_PACKAGES = ("agent_core", "agent_core_broker", "agent_core_supervisor", "support")
EXECUTABLE_SUFFIXES = (".py", ".pth", ".so", ".pyx", ".pyd", ".sh")
_GIT = ("git", "-c", "core.quotePath=false")


class IdentityError(Exception):
    pass


@dataclass(frozen=True)
class ExecutionIdentity:
    execution_sha: str  # E
    approval_commit: str  # V (the checkout)
    approved: frozenset[str]  # the digests V approves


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


def _is_commit(root: Path, sha: str) -> bool:
    if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        return False
    try:
        return _git(root, "cat-file", "-t", sha).strip() == "commit"
    except IdentityError:
        return False


def _allowed_between(path: str) -> bool:
    return path == APPROVAL_FILE or path.startswith("docs/") or path.endswith(".md")


def parse_approved(text: str) -> frozenset[str]:
    """The approved digests, read without executing the file: exactly one
    assignment ``APPROVED_RUN_SPECS: frozenset[str] = frozenset({...})`` of
    64-hex string literals."""
    tree = ast.parse(text)
    found = [
        n
        for n in tree.body
        if isinstance(n, ast.AnnAssign)
        and isinstance(n.target, ast.Name)
        and n.target.id == "APPROVED_RUN_SPECS"
    ]
    if len(found) != 1 or found[0].value is None:
        raise IdentityError("the approval list is not one plain assignment")
    call = found[0].value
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
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise IdentityError("an approved digest is not a SHA-256")
        digests.append(value)
    return frozenset(digests)


def _module_files(modules: Mapping[str, ModuleType | None]) -> Iterable[tuple[str, str | None]]:
    for name, module in list(modules.items()):
        if module is None or name.split(".", 1)[0] not in PROJECT_PACKAGES:
            continue
        yield name, getattr(module, "__file__", None)


def verify_execution(
    root: Path,
    execution_sha: str,
    *,
    modules: Mapping[str, ModuleType | None] | None = None,
) -> ExecutionIdentity:
    """E and V, verified from the checkout at ``root`` (``IdentityError``
    otherwise). ``modules``: the loaded modules to check (``sys.modules``)."""
    root = root.resolve()
    if not _is_commit(root, execution_sha):
        raise IdentityError("the execution code E is not a commit of this repository")
    head = _git(root, "rev-parse", "HEAD").strip()
    if head == execution_sha:
        raise IdentityError("no separate approval commit: the checkout is E itself")
    try:
        _git(root, "merge-base", "--is-ancestor", execution_sha, head)
    except IdentityError as exc:
        raise IdentityError("the approval commit V does not descend from E") from exc
    changed = [p for p in _git(root, "diff", "--name-only", execution_sha, head).split("\n") if p]
    moved = sorted(p for p in changed if not _allowed_between(p))
    if moved:
        raise IdentityError(f"{len(moved)} path(s) that run changed between E and V")
    dirty = _git(root, "status", "--porcelain", "--untracked-files=all", "--", *CODE_PATHS)
    if dirty.strip():
        raise IdentityError("modified or untracked files among the code paths")
    ignored = _git(
        root, "ls-files", "--others", "--ignored", "--exclude-standard", "--", *CODE_PATHS
    ).split("\n")
    stray = sorted(p for p in ignored if p.endswith(EXECUTABLE_SUFFIXES))
    if stray:
        raise IdentityError(f"{len(stray)} ignored executable input(s) among the code paths")
    tracked = {
        (root / p).resolve() for p in _git(root, "ls-files", "--", *CODE_PATHS).split("\n") if p
    }
    for name, file in _module_files(sys.modules if modules is None else modules):
        if file is None:
            raise IdentityError(f"module {name} has no file")
        if Path(file).resolve() not in tracked:
            raise IdentityError(f"module {name} is not loaded from a tracked file of the checkout")
    approved = parse_approved(_git(root, "show", f"{head}:{APPROVAL_FILE}"))
    return ExecutionIdentity(execution_sha, head, approved)
