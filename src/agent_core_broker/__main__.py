"""P2 command line (WP2-02): ``init`` the execution record, or ``serve``.

``serve`` runs the broker with the fake backend only (WP2-02: no Docker). The
key file holds the broker key as hex and must not be readable by group or
others. Prints ``serving`` once the socket accepts connections.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import stat
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from agent_core.types.ids import BrokerInstanceId, SiteId
from agent_core.types.safety import SecretKey
from agent_core_broker.docker_api import DockerAPI, DockerError
from agent_core_broker.docker_backend import DockerProfile, DockerSandbox
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.record import ExecutionRecord
from agent_core_broker.server import Broker

SITE = SiteId("devp2")


class SystemMonotonic:
    def monotonic_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000


def _key(path: Path) -> SecretKey:
    info = path.stat()
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise SystemExit("the broker key file must not be readable by group or others")
    return SecretKey(bytes.fromhex(path.read_text().strip()))


def _instance() -> BrokerInstanceId:
    random_bits = int.from_bytes(os.urandom(10), "big")
    return BrokerInstanceId.compose(SITE, time.time_ns() // 1_000_000, random_bits)


def _parser() -> argparse.ArgumentParser:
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
            args = _parser().parse_args(args_list)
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "init":
        ExecutionRecord.create(args.record, _key(args.key_file)).close()
        print("record created")
        return 0
    if not args.socket.is_absolute():
        raise SystemExit("the socket path must be absolute")
    backend: object = FakeSandbox()
    profiles = frozenset(args.profile)
    if args.backend == "docker":
        if not (args.image_digest and args.image_id and args.staging):
            raise SystemExit("the docker backend needs --image-digest, --image-id, --staging")
        profile = DockerProfile(image_digest=args.image_digest, image_id=args.image_id)
        docker = DockerSandbox(DockerAPI(args.docker_socket), profile, args.staging)
        diagnosis = docker.self_diagnose()
        print(
            f"self-diagnosis {sorted(k for k, v in diagnosis.checks.items() if not v)}", flush=True
        )
        backend, profiles = docker, frozenset({profile.profile_hash()})
    supervisor = None
    if args.supervisor_socket is not None:
        if args.supervisor_key_file is None or args.supervisor_uid is None:
            raise SystemExit("the supervisor needs --supervisor-key-file and --supervisor-uid")
        from agent_core_supervisor.client import SupervisorClient, unix_connector

        supervisor = SupervisorClient(
            connector=unix_connector(args.supervisor_socket),
            key=_key(args.supervisor_key_file).reveal(),
            ds_uid=args.supervisor_uid,
        )
    broker = Broker.open(
        record_path=args.record,
        sandbox=backend,
        key=_key(args.key_file),
        p1_uid=args.p1_uid,
        instance_id=_instance(),
        clock=SystemMonotonic(),
        allowed_profiles=profiles,
        supervisor=supervisor,
        diagnostics_without_supervisor=args.diagnostics_without_supervisor,
        # D122 (D122-1 decision 4): P2's own launch takes only a supervisor
        # port its requests can bound (the socket client has ``time_limit``)
        require_bounded_supervisor=True,
    )
    if broker.record_error is None:
        try:
            recovered = broker.recover_backend()
        except DockerError as exc:
            # D124 (P126 INFO #5): the backend's own answer (a removal the
            # daemon refused) ends P2 with its reason; nothing is served, so
            # no START is taken while a leftover may still exist. Any other
            # exception is not caught here.
            broker.close()
            raise SystemExit(
                f"the backend recovery failed (nothing is served): DockerError: {exc}"
            ) from exc
        for line in recovered:
            print(f"recovered: {line}", flush=True)
    note = "" if broker.record_error is None else " (execution record unavailable)"
    broker.serve(args.socket, ready=lambda: print("serving" + note, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
