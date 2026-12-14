"""D130 (carry-over 2): whether a P2 started with given arguments may serve
a formal run (``agent_core_broker.launch_args.supervision_problem``).

A formal run needs P2 serving with its supervisor. The dev environment's
fixed-diagnostics mode (``--diagnostics-without-supervisor``, D17) is
refused for it -- also when the supervisor is named too, and however the
parser lets it be written. The arguments are read by ``main``'s own parser
(``launch_args.parser``, apart from ``__main__``: the E-6 coordinator reads
P2's launch without importing the command line, D121): nothing is started
and nothing is printed. ``main`` itself is unchanged:
outside a formal run the diagnostics mode still serves.

- S-1: the supervised P2 may serve; S-2: the diagnostics mode is refused;
  S-3: no supervisor; S-4: not serve, or arguments that do not parse;
  S-5: ``main``'s parser is unchanged.

Synthetic only: nothing is started."""

from __future__ import annotations

import pytest

from agent_core_broker import __main__ as main_module
from agent_core_broker import launch_args as cli

BASE = (
    "serve", "--socket", "/run/p2.sock", "--record", "/var/lib/p2.db",
    "--key-file", "/etc/p2.key", "--p1-uid", "1001",
)  # fmt: skip
SUPERVISOR = (
    "--supervisor-socket", "/run/ds.sock", "--supervisor-key-file", "/etc/ds.key",
    "--supervisor-uid", "1003",
)  # fmt: skip


def test_s_1_the_supervised_p2_may_serve(capsys: pytest.CaptureFixture[str]) -> None:
    """S-1 (new): P2 serving with its supervisor (all three arguments)."""
    assert cli.supervision_problem([*BASE, *SUPERVISOR]) is None
    assert cli.supervision_problem((*BASE, "--backend", "docker", *SUPERVISOR)) is None
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "extra",
    [
        ("--diagnostics-without-supervisor",),
        (*SUPERVISOR, "--diagnostics-without-supervisor"),
        (*SUPERVISOR, "--diag"),
        ("--diagnostics-without",),
    ],
)
def test_s_2_the_diagnostics_mode_is_refused(extra: tuple[str, ...]) -> None:
    """S-2 (new): the diagnostics mode, with or without the supervisor's
    arguments, also abbreviated as the parser allows."""
    assert cli.supervision_problem([*BASE, *extra]) == cli.WITHOUT_SUPERVISOR


@pytest.mark.parametrize(
    "extra",
    [(), SUPERVISOR[:2], SUPERVISOR[:4], SUPERVISOR[2:]],
)
def test_s_3_no_supervisor_is_refused(extra: tuple[str, ...]) -> None:
    """S-3 (new): P2 without its supervisor, or with only part of it (P2
    itself refuses a socket without its key and uid)."""
    assert cli.supervision_problem([*BASE, *extra]) == cli.NO_SUPERVISOR


@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        ((), "NOT_SERVE"),
        (("init", "--record", "/r", "--key-file", "/k"), "NOT_SERVE"),
        (("--help",), "NOT_SERVE"),
        ((*BASE, *SUPERVISOR, "--unknown"), "UNPARSED"),
        ((*BASE[:-2], *SUPERVISOR), "UNPARSED"),
        ((*BASE, *SUPERVISOR, "--help"), "UNPARSED"),
        ((*BASE, *SUPERVISOR[:-1], "x"), "UNPARSED"),
    ],
)
def test_s_4_not_serve_or_unparsed_is_refused(
    argv: tuple[str, ...], problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """S-4 (new): another command, or arguments ``main`` would not accept,
    are refused; nothing is printed and nothing exits."""
    assert cli.supervision_problem(argv) == getattr(cli, problem)
    assert capsys.readouterr() == ("", "")


def test_s_5_mains_parser_is_unchanged() -> None:
    """S-5 (held): outside a formal run the diagnostics mode still parses
    as before (``main`` reads the same parser)."""
    assert vars(main_module)["parser"] is cli.parser
    args = cli.parser().parse_args([*BASE, "--diagnostics-without-supervisor"])
    assert args.command == "serve"
    assert args.diagnostics_without_supervisor is True
    assert args.supervisor_socket is None
    args = cli.parser().parse_args([*BASE, *SUPERVISOR])
    assert args.diagnostics_without_supervisor is False
    assert args.supervisor_uid == 1003
