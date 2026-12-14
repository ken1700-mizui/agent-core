"""P2's command-line arguments (D130): the parser ``python -m
agent_core_broker`` reads (``__main__.main``), and whether a P2 started with
given arguments may serve a formal run (``supervision_problem``).

Kept apart from ``__main__`` so that a reader of the arguments (the E-6
coordinator checks P2's launch) neither imports nor runs the command line
(D121, D120 decision 4: the E-6 path does not start P2 through the CLI).
Nothing here starts anything or prints anything.
"""

from __future__ import annotations

import argparse
import contextlib
import io
from collections.abc import Sequence
from pathlib import Path


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent_core_broker")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--record", type=Path, required=True)
    init.add_argument("--key-file", type=Path, required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--socket", type=Path, required=True)
    serve.add_argument("--record", type=Path, required=True)
    serve.add_argument("--key-file", type=Path, required=True)
    serve.add_argument("--p1-uid", type=int, required=True)
    serve.add_argument("--profile", action="append", default=[])
    serve.add_argument("--backend", choices=("fake", "docker"), default="fake")
    serve.add_argument("--image-digest", default="")
    serve.add_argument("--image-id", default="")
    serve.add_argument("--staging", type=Path, default=None)
    serve.add_argument("--docker-socket", type=Path, default=Path("/var/run/docker.sock"))
    # S-R01 (D20): the Deadline Supervisor. Without it every start is refused,
    # unless --diagnostics-without-supervisor names the dev environment's
    # fixed-diagnostics mode (D17): never a formal path, never untrusted code.
    serve.add_argument("--supervisor-socket", type=Path, default=None)
    serve.add_argument("--supervisor-key-file", type=Path, default=None)
    serve.add_argument("--supervisor-uid", type=int, default=None)
    serve.add_argument("--diagnostics-without-supervisor", action="store_true")
    return parser


# D130: why a P2 started with given arguments may not serve a formal run
NOT_SERVE = "P2 was not started with serve"
UNPARSED = "P2's arguments do not parse"
WITHOUT_SUPERVISOR = "P2 serves without a supervisor (--diagnostics-without-supervisor)"
NO_SUPERVISOR = (
    "P2 serves with no supervisor (--supervisor-socket, --supervisor-key-file, --supervisor-uid)"
)


def supervision_problem(argv: Sequence[str]) -> str | None:
    """D130: why a P2 started with ``argv`` (its arguments after the program,
    as ``main`` takes them) may not serve a formal run, or None. A formal run
    needs P2 serving with its supervisor; the dev environment's
    fixed-diagnostics mode (``--diagnostics-without-supervisor``, D17) is
    refused, also when the supervisor is named too. The arguments are read by
    ``main``'s own parser (an abbreviation means what it means there);
    nothing is started and nothing is printed."""
    args_list = list(argv)
    if not args_list or args_list[0] != "serve":
        return NOT_SERVE
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            args = parser().parse_args(args_list)
    except SystemExit:
        return UNPARSED
    if args.diagnostics_without_supervisor:
        return WITHOUT_SUPERVISOR
    if (
        args.supervisor_socket is None
        or args.supervisor_key_file is None
        or args.supervisor_uid is None
    ):
        return NO_SUPERVISOR
    return None
