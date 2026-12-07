"""D121 (D120 decision 4): the E-6 path does not rely on the CLI ``serve``.

The CLI ``python -m agent_core_broker serve`` has no inbox option (D120
T11-F4: without an inbox only programs with no input are prepared). The
owner decided not to add one, on the condition that the E-6 path (its
harness and coordinator) does not start P2 through that CLI. This test
keeps it so: no E-6 support module runs or imports the broker's (or the
supervisor's) command line, and the only process an E-6 support module
starts is ``git`` (``e6_identity``, the source identity). P2 is built in
the test process (``broker_world.make_broker``, FC-08).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

SUPPORT = Path(__file__).resolve().parents[1] / "support"
CLI = re.compile(r"agent_core_(broker|supervisor)(\.__main__|['\"]?\s*,\s*['\"]serve|\s+serve)")
PROCESS_MODULES = {"subprocess", "multiprocessing", "pty"}
PROCESS_CALLS = {"system", "popen", "execv", "execve", "execvp", "spawnv", "fork", "posix_spawn"}


def _modules() -> list[Path]:
    found = sorted(SUPPORT.glob("e6_*.py"))
    assert found, SUPPORT
    return found


def test_no_e6_module_names_the_broker_cli() -> None:
    for path in _modules():
        text = path.read_text(encoding="utf-8")
        assert CLI.search(text) is None, path.name
        assert "-m agent_core_broker" not in text, path.name


def test_only_e6_identity_starts_a_process_and_only_git() -> None:
    starters: dict[str, set[str]] = {}
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names} & PROCESS_MODULES
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in PROCESS_MODULES:
                    names.add(node.module.split(".")[0])
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr in PROCESS_CALLS
            ):
                names.add(f"os.{node.attr}")
        if names:
            starters[path.name] = names
    assert starters == {"e6_identity.py": {"subprocess"}}, starters
    identity = (SUPPORT / "e6_identity.py").read_text(encoding="utf-8")
    calls = re.findall(r"subprocess\.run\([^\[]*\[\s*([^,\]]+)", identity)
    assert calls, "e6_identity runs no command"
    assert set(calls) == {"*_GIT"}, calls  # every command starts with the git binary
    assert re.search(r"^_GIT = \(\s*\"[^\"]*git\"", identity, re.MULTILINE), "_GIT is not git"
